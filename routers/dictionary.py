from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi import Path as FastAPIPath
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from app.error_envelope import QueryOutcome, QueryResponseEnvelope

logger = logging.getLogger("km_lexicon.routers.dictionary")
router = APIRouter(tags=["Dictionary"])

_DB_ENV_KEYS: tuple[str, ...] = (
    "CORPUS_DB_PATH",
    "SQLITE_DB_PATH",
    "DB_PATH",
    "DATABASE_PATH",
    "SQLITE_PATH",
    "DICTIONARY_DB_PATH",
)

_DB_ATTR_NAMES: tuple[str, ...] = (
    "DB_PATH",
    "DATABASE_PATH",
    "SQLITE_PATH",
    "CORPUS_DB_PATH",
    "DEFAULT_DB_PATH",
)

DB_PATH = os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db")

_SUPPORTED_LANG_CODES: frozenset[str] = frozenset(
    {
        "km",
        "en",
        "fr",
        "th",
        "lo",
        "vi",
        "zh",
        "ja",
        "ko",
        "sa",
        "pi",
        "de",
        "es",
    }
)
_LANG_TAG_RE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})?$")
_TABLE_COLUMNS_CACHE: dict[tuple[str, str], set[str]] = {}


def _clean_non_empty_str(value: Any, field_label: str) -> str:
    if not isinstance(value, str) or isinstance(value, bool):
        raise TypeError(f"{field_label} must be a non-empty string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_label} must not be blank")
    return cleaned


class CognateInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    language: str
    related_form: str
    note: str

    @field_validator("language", mode="before")
    @classmethod
    def _validate_language(cls, v: Any) -> str:
        return _clean_non_empty_str(v, "cognate language")

    @field_validator("related_form", mode="before")
    @classmethod
    def _validate_related_form(cls, v: Any) -> str:
        return _clean_non_empty_str(v, "cognate related_form")

    @field_validator("note", mode="before")
    @classmethod
    def _validate_note(cls, v: Any) -> str:
        return _clean_non_empty_str(v, "cognate note")


class DictionaryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="allow", protected_namespaces=())

    headword: str
    norm_headword: str | None = None
    definition: str
    target_lang: str
    pos: str | None = None
    register: str | None = None
    ipa_transcription: str | None = None
    audio_target: str | None = None
    cognates: list[CognateInput] | None = None

    @field_validator("headword", mode="before")
    @classmethod
    def _validate_headword(cls, v: Any) -> str:
        return _clean_non_empty_str(v, "headword")

    @field_validator("definition", mode="before")
    @classmethod
    def _validate_definition(cls, v: Any) -> str:
        return _clean_non_empty_str(v, "definition")

    @field_validator("target_lang", mode="before")
    @classmethod
    def _validate_target_lang(cls, v: Any) -> str:
        if not isinstance(v, str) or isinstance(v, bool):
            raise TypeError("target_lang must be a valid non-empty string")
        normalized = v.strip().lower()
        if not normalized:
            raise ValueError("target_lang must not be blank")
        if not _LANG_TAG_RE.match(normalized):
            raise ValueError(f"target_lang '{v}' is not a valid language code")
        primary = normalized.split("-", 1)[0]
        if primary not in _SUPPORTED_LANG_CODES:
            raise ValueError(f"target_lang '{v}' is not a supported language")
        return normalized

    @field_validator("cognates", mode="before")
    @classmethod
    def _validate_cognates_container(cls, v: Any) -> Any:
        if v is None:
            return None
        if not isinstance(v, list) or len(v) == 0:
            raise ValueError("cognates must be a non-empty list of cognate objects")
        return v

    @model_validator(mode="after")
    def _finalize_norm_headword(self) -> DictionaryCreateRequest:
        if self.norm_headword is not None:
            if not isinstance(self.norm_headword, str) or isinstance(
                self.norm_headword, bool
            ):
                raise ValueError("norm_headword must be a string")
            stripped_norm = self.norm_headword.strip()
            self.norm_headword = stripped_norm or self.headword.lower()
        else:
            self.norm_headword = self.headword.lower()
        return self


def _resolve_db_path() -> Path:
    """Resolve active SQLite path across overrides, main module, and environment."""
    for mod_name in ("main", "routers.search"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            for attr in _DB_ATTR_NAMES:
                candidate = getattr(mod, attr, None)
                if isinstance(candidate, (str, os.PathLike)) and str(candidate).strip():
                    return Path(candidate)

    try:
        import main as main_mod

        for attr in _DB_ATTR_NAMES:
            main_db = getattr(main_mod, attr, None)
            if isinstance(main_db, (str, os.PathLike)) and str(main_db).strip():
                return Path(main_db)
    except (GeneratorExit, StopIteration):
        raise
    except (
        AttributeError,
        ImportError,
        KeyError,
        LookupError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as exc:
        logger.debug("Failed resolving database path from main module: %s", exc)

    if isinstance(DB_PATH, (str, os.PathLike)) and str(DB_PATH).strip():
        return Path(DB_PATH)

    for env_key in _DB_ENV_KEYS:
        env_val = os.getenv(env_key)
        if env_val and env_val.strip():
            return Path(env_val.strip())

    return Path("chuon_nath_fts.db")


def _open_sqlite_connection(db_file: Path) -> sqlite3.Connection:
    """Open a tuned SQLite connection with row access and busy timeout configured."""
    conn = sqlite3.connect(str(db_file), timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    return conn


def _get_columns(conn: sqlite3.Connection, db_key: str) -> set[str]:
    cache_key = (db_key, "dictionary")
    cached = _TABLE_COLUMNS_CACHE.get(cache_key)
    if cached is not None:
        return cached
    rows = conn.execute("PRAGMA table_info(dictionary)").fetchall()
    cols = {row[1] for row in rows if len(row) > 1}
    if cols:
        _TABLE_COLUMNS_CACHE[cache_key] = cols
    return cols


def _parse_cognates_from_row(row: sqlite3.Row, cols: set[str]) -> list[dict[str, Any]]:
    raw_val = None
    if "cognates_json" in cols and row["cognates_json"]:
        raw_val = row["cognates_json"]
    elif "cognates" in cols and row["cognates"]:
        raw_val = row["cognates"]

    if raw_val is None:
        return []
    if isinstance(raw_val, list):
        return [item for item in raw_val if isinstance(item, dict)]
    if isinstance(raw_val, str):
        try:
            parsed = json.loads(raw_val)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
    return []


def _entry_from_row(
    row: sqlite3.Row,
    cols: set[str],
    fallback_headword: str,
    fallback_definition: str = "",
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": row["id"] if "id" in cols and row["id"] is not None else 0,
        "headword": row["headword"]
        if "headword" in cols and row["headword"]
        else fallback_headword,
        "norm_headword": (
            row["norm_headword"]
            if "norm_headword" in cols and row["norm_headword"]
            else fallback_headword.strip().lower()
        ),
        "pos": row["pos"] if "pos" in cols else None,
        "definition": (
            row["definition"]
            if "definition" in cols and row["definition"] is not None
            else fallback_definition
        ),
        "register": row["register"] if "register" in cols else None,
        "ipa_transcription": row["ipa_transcription"]
        if "ipa_transcription" in cols
        else None,
        "audio_target": row["audio_target"] if "audio_target" in cols else None,
    }
    if "target_lang" in cols and row["target_lang"] is not None:
        data["target_lang"] = row["target_lang"]
    cognates = _parse_cognates_from_row(row, cols)
    if cognates:
        data["cognates"] = cognates
    return data


def _get_db_dep():
    db_file = _resolve_db_path()
    conn = _open_sqlite_connection(db_file)
    try:
        yield conn
    finally:
        conn.close()


@router.post(
    "/dictionary",
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {
            "model": QueryResponseEnvelope,
            "description": "Duplicate dictionary entry",
        },
        422: {
            "model": QueryResponseEnvelope,
            "description": "Invalid dictionary entry payload",
        },
    },
)
async def create_dictionary_entry(
    payload: DictionaryCreateRequest,
    db: sqlite3.Connection = Depends(_get_db_dep),
) -> dict[str, Any]:
    """Create a validated dictionary entry while rejecting duplicates and invalid fields."""
    db_file = _resolve_db_path()
    if not db_file.exists():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Dictionary database not available",
        )

    hw_clean = payload.headword.strip()
    def_clean = payload.definition.strip()
    norm_clean = (payload.norm_headword or hw_clean.lower()).strip()
    lookup_keys = sorted({hw_clean.lower(), norm_clean.lower()})

    cognates_out = (
        [c.model_dump() for c in payload.cognates]
        if payload.cognates is not None
        else []
    )

    try:
        with db as conn:
            cols = _get_columns(conn, str(db_file.resolve()))
            if "headword" not in cols or "definition" not in cols:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Dictionary schema missing required columns",
                )

            placeholders_keys = ", ".join("?" for _ in lookup_keys)
            dup_predicates = [f"LOWER(TRIM(headword)) IN ({placeholders_keys})"]
            dup_params: list[Any] = list(lookup_keys)

            if "norm_headword" in cols:
                dup_predicates.append(
                    f"LOWER(TRIM(COALESCE(norm_headword, ''))) IN ({placeholders_keys})"
                )
                dup_params.extend(lookup_keys)

            dup_sql = (
                f"SELECT 1 FROM dictionary WHERE ({' OR '.join(dup_predicates)}) LIMIT 1"
            )
            if conn.execute(dup_sql, dup_params).fetchone() is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Duplicate dictionary entry for headword '{hw_clean}'",
                )

            insert_cols: list[str] = ["headword", "definition"]
            insert_vals: list[Any] = [hw_clean, def_clean]

            optional_fields: tuple[tuple[str, Any], ...] = (
                ("norm_headword", norm_clean if "norm_headword" in cols else None),
                ("target_lang", payload.target_lang if "target_lang" in cols else None),
                (
                    "pos",
                    payload.pos
                    if ("pos" in cols and payload.pos is not None)
                    else None,
                ),
                (
                    "register",
                    payload.register
                    if ("register" in cols and payload.register is not None)
                    else None,
                ),
                (
                    "ipa_transcription",
                    payload.ipa_transcription
                    if (
                        "ipa_transcription" in cols
                        and payload.ipa_transcription is not None
                    )
                    else None,
                ),
                (
                    "audio_target",
                    payload.audio_target
                    if ("audio_target" in cols and payload.audio_target is not None)
                    else None,
                ),
                (
                    "cognates_json",
                    json.dumps(cognates_out, ensure_ascii=False)
                    if ("cognates_json" in cols and cognates_out)
                    else None,
                ),
            )
            for col_name, val in optional_fields:
                if val is not None:
                    insert_cols.append(col_name)
                    insert_vals.append(val)

            placeholders = ", ".join("?" for _ in insert_cols)
            col_list = ", ".join(insert_cols)
            cursor = conn.execute(
                f"INSERT INTO dictionary ({col_list}) VALUES ({placeholders})",
                insert_vals,
            )
            new_id = cursor.lastrowid or 0
    except HTTPException:
        raise
    except (GeneratorExit, StopIteration):
        raise
    except (
        sqlite3.Error,
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        logger.exception("Failed inserting dictionary entry '%s'", hw_clean)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist dictionary entry",
        )

    entry_data: dict[str, Any] = {
        "id": new_id,
        "headword": hw_clean,
        "norm_headword": norm_clean,
        "definition": def_clean,
        "target_lang": payload.target_lang,
        "pos": payload.pos,
        "register": payload.register,
        "ipa_transcription": payload.ipa_transcription,
        "audio_target": payload.audio_target,
        "cognates": cognates_out,
    }
    return {
        "outcome": QueryOutcome.PERMITTED.value,
        "id": new_id,
        "headword": hw_clean,
        "norm_headword": norm_clean,
        "definition": def_clean,
        "target_lang": payload.target_lang,
        "cognates": cognates_out,
        "entry": entry_data,
        "data": entry_data,
    }


@router.get(
    "/dictionary/{term}",
    responses={
        404: {
            "model": QueryResponseEnvelope,
            "description": "Dictionary entry not found",
        },
        422: {"model": QueryResponseEnvelope, "description": "Blank term parameter"},
    },
)
async def get_dictionary_entry_by_term(
    term: str = FastAPIPath(..., min_length=1),
    register: str | None = Query(default=None),
    db: sqlite3.Connection = Depends(_get_db_dep),
) -> dict[str, Any]:
    """Lookup a dictionary entry by headword or normalized headword."""
    cleaned = term.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Path parameter 'term' must not be blank",
        )

    db_file = _resolve_db_path()
    if not db_file.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dictionary entry '{cleaned}' not found",
        )

    term_lower = cleaned.lower()
    try:
        cols = _get_columns(db, str(db_file.resolve()))
        if "headword" not in cols:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dictionary entry '{cleaned}' not found",
            )

        reg_clause = (
            " AND LOWER(TRIM(COALESCE(register, ''))) = LOWER(TRIM(?))"
            if (register and "register" in cols)
            else ""
        )
        params: list[Any] = [term_lower]
        where_parts = ["LOWER(TRIM(headword)) = ?"]
        if "norm_headword" in cols:
            where_parts.append("LOWER(TRIM(COALESCE(norm_headword, ''))) = ?")
            params.append(term_lower)
        if reg_clause:
            params.append(register)

        sql = (
            f"SELECT * FROM dictionary WHERE ({' OR '.join(where_parts)})"
            f"{reg_clause} LIMIT 1"
        )
        row = db.execute(sql, params).fetchone()
        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dictionary entry '{cleaned}' not found",
            )
        entry_data = _entry_from_row(row, cols, fallback_headword=cleaned)
    except HTTPException:
        raise
    except (GeneratorExit, StopIteration):
        raise
    except (
        sqlite3.Error,
        KeyError,
        LookupError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as exc:
        logger.warning("Dictionary entry lookup error for '%s': %s", cleaned, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error querying dictionary entry",
        )

    return {
        "outcome": QueryOutcome.PERMITTED.value,
        "headword": entry_data["headword"],
        "data": entry_data,
        "entry": entry_data,
    }
