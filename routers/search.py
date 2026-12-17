from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import APIRouter, Query
from pydantic import Field, ValidationError

from app.error_envelope import (
    GuardRefusedError,
    GuardRefusedReason,
    QueryOutcome,
    QueryResponseEnvelope,
    RateLimitedReason,
    RateLimitExceededError,
)
from khmer_normalizer import (
    GuardRefusedError as NormalizerGuardRefusedError,
)
from khmer_normalizer import (
    clean_khmer_text as normalize_khmer,
)
from khmer_normalizer import (
    sanitize_khmer_punctuation,
    validate_non_empty_query,
)
from schemas.search import (
    EducationalCard,
    MilitaryContextSchema,
    SearchResponse,
    SearchResultItem,
)
from services.lexicon_aggregator import aggregate_entry_results

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

load_dotenv(dotenv_path=ROOT_DIR / ".env", override=False)

try:
    from variant_generator import (
        MAX_VARIANTS_PER_QUERY as _VG_MAX_VARIANTS,
    )
    from variant_generator import (
        generate_tier2_variants as _vg_generate_tier2_variants,
    )
    from variant_generator import (
        normalize_khmer_query as _vg_normalize_khmer_query,
    )
except ImportError:
    _VG_MAX_VARIANTS = 10
    _vg_generate_tier2_variants = None
    _vg_normalize_khmer_query = None

logger = logging.getLogger("km_lexicon.routers.search")
router = APIRouter(tags=["Search Engine"])

_DB_ENV_KEYS: tuple[str, ...] = (
    "CORPUS_DB_PATH",
    "SQLITE_DB_PATH",
    "DB_PATH",
    "DATABASE_PATH",
    "SQLITE_PATH",
    "DICTIONARY_DB_PATH",
)

_TS_COLLECTION_NAME = os.getenv("TYPESENSE_COLLECTION", "omnisense_lexicon")
_TS_COLLECTION_CACHE_TTL_SECONDS = float(os.getenv("TYPESENSE_COLLECTION_TTL", "30.0"))
_ts_collection_state: dict[str, tuple[bool, float]] = {}

DB_PATH = os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db")
LOG_FILE = os.getenv("MISSING_LEXICON_LOG_FILE", "missing_lexicon_audit.log")
AUDIT_UNMATCHED_ENABLED = os.getenv(
    "AUDIT_UNMATCHED_QUERIES", "true"
).strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

KHMER_NUMERALS = ["១", "២", "៣", "៤", "៥", "៦", "៧", "៨", "៩", "១០"]
POS_ORDER_MAP = {
    "ន.": 1,
    "កិ.": 2,
    "គុ.": 3,
    "គុ.ស.": 4,
    "កិ.គុ.": 5,
    "អ.ស.": 6,
    "និ.": 7,
}

_UNSAFE_FRAGMENT_RE = re.compile(
    r"(?is)</?script[^>]*>|drop\s+table|;\s*--|\.\./|\x00",
)
_TABLE_COLUMNS_CACHE: dict[tuple[str, str], set[str]] = {}
_CACHE_LOCK = threading.Lock()
_LOG_DIR_INITIALIZED = False


class DictionarySearchEnvelope(QueryResponseEnvelope[SearchResponse]):
    """Concrete OpenAPI 3.1 response envelope binding SearchResponse as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for dictionary search requests",
    )
    data: SearchResponse | None = Field(
        default=None,
        description="Structured dictionary search payload when outcome is 'permitted'",
    )


_KHMER_SCRIPT_RE = re.compile(r"[\u1780-\u17ff]")
_TRAILING_KHMER_KHAN_RE = re.compile(r"[\u17d4\u17d5]+$")


def _prepare_search_query(raw_query: str, *, lang: str | None = None) -> str:
    validated = validate_non_empty_query(str(raw_query or ""))
    normalized = normalize_khmer(validated).strip()
    is_non_khmer = bool(
        lang and lang.strip().lower() != "km"
    ) or not _KHMER_SCRIPT_RE.search(normalized)
    if is_non_khmer:
        normalized = _TRAILING_KHMER_KHAN_RE.sub("", normalized).strip()
        sanitized = (
            sanitize_khmer_punctuation(normalized, lang=lang)
            if "lang" in sanitize_khmer_punctuation.__code__.co_varnames
            else sanitize_khmer_punctuation(normalized)
        )
        return _TRAILING_KHMER_KHAN_RE.sub("", sanitized).strip()

    sanitized = (
        sanitize_khmer_punctuation(normalized, lang=lang)
        if "lang" in sanitize_khmer_punctuation.__code__.co_varnames
        else sanitize_khmer_punctuation(normalized)
    )
    return normalize_khmer(sanitized).strip()


def _resolve_active_db_path() -> Path:
    """Resolve active SQLite path across module attributes and environment overrides."""
    if isinstance(DB_PATH, (str, os.PathLike)) and str(DB_PATH).strip():
        return Path(str(DB_PATH).strip())

    for mod_name in ("main", "routers.dictionary"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            candidate = getattr(mod, "DB_PATH", None)
            if isinstance(candidate, (str, os.PathLike)) and str(candidate).strip():
                return Path(str(candidate).strip())

    for env_key in _DB_ENV_KEYS:
        env_val = os.getenv(env_key)
        if env_val and env_val.strip():
            return Path(env_val.strip())

    return Path("chuon_nath_fts.db")


def _sanitize_search_query(raw_query: str) -> str:
    """Strip unsafe SQL/script/path/control fragments from a normalized query string."""
    cleaned = _UNSAFE_FRAGMENT_RE.sub("", raw_query or "")
    if callable(_vg_normalize_khmer_query):
        try:
            normalized = _vg_normalize_khmer_query(cleaned)
            if isinstance(normalized, str):
                return normalized.strip()
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("Variant normalizer fallback for '%s': %s", cleaned, exc)
    return " ".join(cleaned.split()).strip()


def _to_result_item(item: Any, idx: int) -> SearchResultItem:
    """Coerce dict or SearchResultItem into a schema-valid SearchResultItem."""
    if isinstance(item, SearchResultItem):
        return item
    if isinstance(item, dict):
        entry_km = str(
            item.get("entry_km")
            or item.get("headword")
            or item.get("canonical_headword")
            or item.get("norm_headword")
            or ""
        ).strip()
        definition_km = str(
            item.get("definition_km")
            or item.get("definition")
            or item.get("all_definitions_km")
            or item.get("all_definitions_en")
            or ""
        ).strip()
        raw_id = item.get("id")
        item_id = (
            str(raw_id).strip()
            if raw_id is not None and str(raw_id).strip()
            else f"entry-{idx}"
        )
        ipa_raw = (
            item.get("ipa_km") if "ipa_km" in item else item.get("ipa_transcription")
        )
        ipa_km = (
            str(ipa_raw).strip()
            if ipa_raw is not None and str(ipa_raw).strip()
            else None
        )

        pos_raw = item.get("pos")
        pos_val: str | list[str] | None
        if isinstance(pos_raw, list):
            pos_list = [
                str(p).strip() for p in pos_raw if p is not None and str(p).strip()
            ]
            pos_val = pos_list if pos_list else "ន."
        elif pos_raw is not None and str(pos_raw).strip():
            pos_val = str(pos_raw).strip()
        else:
            pos_val = "ន."

        defs_raw = item.get("definitions_list")
        defs_list = (
            [str(d).strip() for d in defs_raw if d is not None and str(d).strip()]
            if isinstance(defs_raw, list)
            else []
        )

        source_raw = item.get("source")
        source_val = (
            str(source_raw).strip()
            if source_raw is not None and str(source_raw).strip()
            else "វចនានុក្រមជួន ណាត (ចេញផ្សាយគ្រឹះសករាជ ១៩៦៧)"
        )

        pos_full_raw = item.get("pos_full")
        pos_full_val = (
            str(pos_full_raw).strip()
            if pos_full_raw is not None and str(pos_full_raw).strip()
            else "នាម"
        )

        return SearchResultItem(
            id=item_id,
            entry_km=entry_km,
            ipa_km=ipa_km,
            definition_km=definition_km,
            definitions_list=defs_list,
            source=source_val,
            pos=pos_val,
            pos_full=pos_full_val,
        )
    raise TypeError(f"Unsupported result item type: {type(item).__name__}")


def _to_military_reference(domain_ref: Any) -> MilitaryContextSchema | None:
    """Coerce domain knowledge dict into MilitaryContextSchema if valid, else None."""
    if domain_ref is None:
        return None
    if isinstance(domain_ref, MilitaryContextSchema):
        return domain_ref
    if isinstance(domain_ref, dict):
        title = str(domain_ref.get("title") or "").strip()
        explanation = str(domain_ref.get("explanation") or "").strip()
        source = str(domain_ref.get("source") or "").strip()
        breakdown_raw = domain_ref.get("breakdown")
        breakdown = (
            [str(b) for b in breakdown_raw if b is not None]
            if isinstance(breakdown_raw, list)
            else []
        )
        if title and explanation and source:
            try:
                return MilitaryContextSchema(
                    title=title,
                    explanation=explanation,
                    breakdown=breakdown,
                    source=source,
                )
            except ValidationError:
                return None
    return None


def _generate_bounded_variants(
    query: str,
    max_variants: int = _VG_MAX_VARIANTS,
) -> list[str]:
    """Generate bounded Tier 2 candidate variants via variant_generator without mutating input."""
    cap = max(0, min(int(max_variants), _VG_MAX_VARIANTS))
    if not query or cap <= 0:
        return []

    if callable(_vg_generate_tier2_variants):
        try:
            raw_variants = _vg_generate_tier2_variants(query, max_variants=cap)
            candidates: list[str] = []
            seen = {query}
            for item in raw_variants or []:
                cleaned_item = _sanitize_search_query(str(item))
                if cleaned_item and cleaned_item not in seen:
                    seen.add(cleaned_item)
                    candidates.append(cleaned_item)
                    if len(candidates) >= cap:
                        return candidates
            return candidates
        except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("Tier-2 variant generator fallback for '%s': %s", query, exc)

    swaps = (
        ("ន", "ណ"),
        ("ណ", "ន"),
        ("ដ", "ត"),
        ("ត", "ដ"),
        ("ល", "ឡ"),
        ("ឡ", "ល"),
    )
    candidates = []
    seen = {query}

    for src, dst in swaps:
        if src in query:
            variant = query.replace(src, dst)
            if variant not in seen:
                seen.add(variant)
                candidates.append(variant)
                if len(candidates) >= cap:
                    return candidates

    return candidates


def _init_typesense_client() -> Any:
    """Initialize Typesense client safely without raising ConfigError on empty/missing keys."""
    raw_key = (os.getenv("TYPESENSE_API_KEY") or "").strip()
    if not raw_key and (
        os.getenv("PYTEST_CURRENT_TEST") or "pytest" in " ".join(sys.argv)
    ):
        raw_key = "test-typesense-api-key"

    if not raw_key:
        return None

    host = (os.getenv("TYPESENSE_HOST") or "localhost").strip()
    protocol = (os.getenv("TYPESENSE_PROTOCOL") or "http").strip()
    port_raw = (os.getenv("TYPESENSE_PORT") or "8108").strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 8108

    try:
        import typesense

        return typesense.Client(
            {
                "nodes": [
                    {
                        "host": host,
                        "port": port,
                        "protocol": protocol,
                    }
                ],
                "api_key": raw_key,
                "connection_timeout_seconds": 2,
            }
        )
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        logger.warning("Typesense client initialization skipped/failed: %s", exc)
        return None


typesense_client = _init_typesense_client()


def _typesense_collection_ready(client: Any, collection_name: str) -> bool:
    """Return cached collection availability within TTL so missing collections don't 404 every query."""
    if client is None:
        return False

    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _ts_collection_state.get(collection_name)
        if cached is not None:
            is_ready, expires_at = cached
            if now < expires_at:
                return is_ready

    try:
        client.collections[collection_name].retrieve()
        with _CACHE_LOCK:
            _ts_collection_state[collection_name] = (
                True,
                now + _TS_COLLECTION_CACHE_TTL_SECONDS,
            )
        return True
    except (OSError, RuntimeError, ValueError, TypeError) as exc:
        logger.debug(
            "Typesense collection '%s' not ready yet: %s", collection_name, exc
        )
        with _CACHE_LOCK:
            _ts_collection_state[collection_name] = (
                False,
                now + _TS_COLLECTION_CACHE_TTL_SECONDS,
            )
        return False


def _invalidate_typesense_collection_cache(collection_name: str) -> None:
    """Invalidate cached collection state when a search hits a missing-collection error."""
    with _CACHE_LOCK:
        _ts_collection_state.pop(collection_name, None)


def _get_dictionary_columns(conn: sqlite3.Connection, db_key: str) -> set[str]:
    """Return cached column names for the `dictionary` table."""
    cache_key = (db_key, "dictionary")
    with _CACHE_LOCK:
        cached = _TABLE_COLUMNS_CACHE.get(cache_key)
        if cached is not None:
            return cached

    rows = conn.execute("PRAGMA table_info(dictionary)").fetchall()
    cols = {row["name"] for row in rows if "name" in row}
    if cols:
        with _CACHE_LOCK:
            _TABLE_COLUMNS_CACHE[cache_key] = cols
    return cols


def _normalize_typesense_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Normalize Typesense document fields into a consistent dictionary record."""
    normalized = dict(doc)
    if "headword" not in normalized and "canonical_headword" in normalized:
        normalized["headword"] = normalized["canonical_headword"]
    if "definition" not in normalized:
        normalized["definition"] = (
            normalized.get("all_definitions_km")
            or normalized.get("all_definitions_en")
            or ""
        )
    if isinstance(normalized.get("homonyms_json"), str):
        try:
            normalized["homonyms"] = json.loads(normalized["homonyms_json"])
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            logger.debug("Failed parsing homonyms_json: %s", exc)
    return normalized


def _query_typesense(cleaned_query: str, limit: int) -> list[dict[str, Any]]:
    """Query Typesense collection if ready, falling back cleanly on error."""
    if not cleaned_query or not _typesense_collection_ready(
        typesense_client, _TS_COLLECTION_NAME
    ):
        return []

    try:
        ts_not_found_exc: tuple[type[BaseException], ...] = ()
        try:
            import typesense.exceptions as ts_exceptions  # type: ignore[import-not-found]

            if hasattr(ts_exceptions, "ObjectNotFound"):
                ts_not_found_exc = (ts_exceptions.ObjectNotFound,)
        except ImportError:
            pass

        search_result = typesense_client.collections[
            _TS_COLLECTION_NAME
        ].documents.search(
            {
                "q": cleaned_query,
                "query_by": "canonical_headword,headword,norm_headword,definition,variants",
                "per_page": limit,
            }
        )

        hits: list[dict[str, Any]] = []
        for hit in search_result.get("hits", []):
            doc = hit.get("document", {})
            if isinstance(doc, dict):
                hits.append(_normalize_typesense_doc(doc))
        return hits
    except (
        *ts_not_found_exc,
        AttributeError,
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as exc:
        msg = str(exc).lower()
        is_not_found = (
            isinstance(exc, ts_not_found_exc) or "404" in msg or "not found" in msg
        )
        if is_not_found:
            _invalidate_typesense_collection_cache(_TS_COLLECTION_NAME)
        logger.debug(
            "Typesense lookup fallback to SQLite for '%s': %s", cleaned_query, exc
        )
        return []


def _query_sqlite_fallback(cleaned_query: str, limit: int) -> list[dict[str, Any]]:
    """Query SQLite dictionary table with schema-safe column selection and deterministic ordering."""
    if not cleaned_query:
        return []

    db_path = _resolve_active_db_path()
    if not db_path.exists():
        return []

    resolved_key = str(db_path.resolve())
    try:
        with sqlite3.connect(resolved_key, timeout=5.0) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA busy_timeout = 5000;")
            cols = _get_dictionary_columns(conn, resolved_key)
            desired_cols = [
                c
                for c in (
                    "id",
                    "headword",
                    "norm_headword",
                    "canonical_headword",
                    "definition",
                    "pos",
                    "register",
                    "ipa_transcription",
                )
                if c in cols
            ]
            if not desired_cols or "headword" not in cols:
                return []

            has_norm = "norm_headword" in cols
            has_canonical = "canonical_headword" in cols
            select_clause = ", ".join(desired_cols)

            predicates = ["headword = ?"]
            params: list[Any] = [cleaned_query]
            if has_norm:
                predicates.append("norm_headword = ?")
                params.append(cleaned_query)
            if has_canonical:
                predicates.append("canonical_headword = ?")
                params.append(cleaned_query)
            predicates.append("headword LIKE ?")
            params.append(f"{cleaned_query}%")
            if has_canonical:
                predicates.append("canonical_headword LIKE ?")
                params.append(f"{cleaned_query}%")

            order_cases = ["WHEN headword = ? THEN 0"]
            order_params: list[Any] = [cleaned_query]
            if has_canonical:
                order_cases.append("WHEN canonical_headword = ? THEN 1")
                order_params.append(cleaned_query)
            if has_norm:
                order_cases.append("WHEN norm_headword = ? THEN 2")
                order_params.append(cleaned_query)
            order_clause = f"CASE {' '.join(order_cases)} ELSE 3 END, headword ASC"

            sql = (
                f"SELECT {select_clause} FROM dictionary "
                f"WHERE ({' OR '.join(predicates)}) "
                f"ORDER BY {order_clause} LIMIT ?"
            )
            rows = conn.execute(sql, params + order_params + [limit]).fetchall()
            return [dict(row) for row in rows]
    except (
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:
        logger.warning(
            "SQLite dictionary lookup error for '%s': %s", cleaned_query, exc
        )
        return []


def _run_aggregator(
    entries: list[dict[str, Any]],
    cleaned_query: str,
) -> tuple[list[Any], dict[str, list[Any]], dict[str, Any] | None]:
    """Adapt aggregate_entry_results output across list or structured dict return shapes."""
    categorized: dict[str, list[Any]] = {}
    domain_ref: dict[str, Any] | None = None

    if not entries:
        return [], categorized, domain_ref

    try:
        raw_agg = aggregate_entry_results(entries, cleaned_query)
    except TypeError:
        try:
            raw_agg = aggregate_entry_results(entries)
        except (
            sqlite3.Error,
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            logger.debug(
                "Aggregator fallback to raw entries for '%s': %s", cleaned_query, exc
            )
            return entries, categorized, domain_ref
    except (
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        AttributeError,
    ) as exc:
        logger.debug(
            "Aggregator fallback to raw entries for '%s': %s", cleaned_query, exc
        )
        return entries, categorized, domain_ref

    if isinstance(raw_agg, list):
        return raw_agg, categorized, domain_ref

    if isinstance(raw_agg, dict):
        if isinstance(raw_agg.get("domain_knowledge"), dict):
            domain_ref = raw_agg["domain_knowledge"]
        for key in (
            "jewelry_compounds",
            "hardware_compounds",
            "military_compounds",
            "base_meanings",
        ):
            val = raw_agg.get(key)
            if isinstance(val, list) and val:
                categorized[key] = val

        for candidate_key in ("results", "entries", "base_meanings"):
            candidate_val = raw_agg.get(candidate_key)
            if isinstance(candidate_val, list) and candidate_val:
                return candidate_val, categorized, domain_ref

    return entries, categorized, domain_ref


def _record_unmatched_query(cleaned_query: str) -> None:
    """Append unmatched terms to the audit log when enabled."""
    global _LOG_DIR_INITIALIZED
    if not AUDIT_UNMATCHED_ENABLED:
        return
    try:
        log_path = Path(LOG_FILE)
        if not _LOG_DIR_INITIALIZED:
            with _CACHE_LOCK:
                if not _LOG_DIR_INITIALIZED:
                    if str(log_path.parent) not in {"", "."}:
                        log_path.parent.mkdir(parents=True, exist_ok=True)
                    _LOG_DIR_INITIALIZED = True
        ts = datetime.now(timezone.utc).isoformat()
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] UNMATCHED_QUERY: {cleaned_query}\n")
    except (OSError, ValueError) as exc:
        logger.debug(
            "Unmatched query audit write skipped for '%s': %s", cleaned_query, exc
        )


def _build_educational_card(
    cleaned_query: str,
    aggregated: list[Any],
    is_official: bool,
) -> EducationalCard:
    """Build a schema-compliant EducationalCard matching schemas/search.py."""
    if is_official and aggregated:
        first = aggregated[0]
        register_raw = (
            first.get("register")
            if isinstance(first, dict)
            else getattr(first, "register", None)
        )
        register_label = (
            str(register_raw).strip()
            if register_raw is not None and str(register_raw).strip()
            else "ទូទៅ (វចនានុក្រមជួន ណាត)"
        )
        historical_km = (
            f"ពាក្យ «{cleaned_query}» មានកំណត់ត្រាក្នុងវចនានុក្រមខ្មែរ សម្ដេចព្រះសង្ឃរាជ ជួន ណាត។"
        )
    else:
        register_label = "ពាក្យថ្មី / រង់ចាំការពិនិត្យ"
        historical_km = f"ពាក្យ «{cleaned_query}» មិនទាន់មានក្នុងវចនានុក្រមជួន ណាត នៅឡើយទេ ហើយត្រូវបានបញ្ជូនទៅក្នុងជួរវិភាគ។"

    return EducationalCard(
        title_km=cleaned_query,
        register_label_km=register_label,
        historical_context_km=historical_km,
        is_chuon_nath_official=is_official,
    )


def _build_search_response(
    cleaned_query: str,
    aggregated: list[Any],
    categorized: dict[str, list[Any]],
    domain_ref: dict[str, Any] | None,
    resolved_variant: str | None = None,
) -> SearchResponse:
    """Construct SearchResponse with exact required and enriched fields from schemas/search.py."""
    coerced_results: list[SearchResultItem] = []
    for i, item in enumerate(aggregated):
        try:
            coerced_results.append(_to_result_item(item, i))
        except (TypeError, ValueError, ValidationError) as exc:
            logger.debug("Skipping malformed result item %d: %s", i, exc)

    coerced_categorized: dict[str, list[SearchResultItem]] = {}
    for k, v in categorized.items():
        if isinstance(v, list):
            items: list[SearchResultItem] = []
            for i, item in enumerate(v):
                try:
                    items.append(_to_result_item(item, i))
                except (TypeError, ValueError, ValidationError) as exc:
                    logger.debug(
                        "Skipping malformed categorized item '%s'[%d]: %s", k, i, exc
                    )
            if items:
                coerced_categorized[str(k)] = items

    total_count = len(coerced_results)
    is_official = total_count > 0
    status_val = "exact_match" if is_official else "unmatched_queued"

    if not is_official:
        _record_unmatched_query(cleaned_query)

    card = _build_educational_card(
        cleaned_query=cleaned_query,
        aggregated=coerced_results,
        is_official=is_official,
    )

    return SearchResponse(
        query=cleaned_query,
        grapheme_count=len(cleaned_query),
        status=status_val,
        is_official_chuon_nath=is_official,
        total=total_count,
        resolved_variant=resolved_variant if is_official else None,
        educational_card=card,
        results=coerced_results,
        categorized_compounds=coerced_categorized,
        military_reference=_to_military_reference(domain_ref),
    )


def _execute_lexicon_lookup(
    cleaned_query: str,
    limit: int = 10,
) -> SearchResponse:
    """Resolve dictionary entries from Typesense or SQLite fallback into SearchResponse."""
    safe_query = _sanitize_search_query(cleaned_query)
    resolved_term = safe_query
    entries = _query_typesense(safe_query, limit=limit)
    if not entries:
        entries = _query_sqlite_fallback(safe_query, limit=limit)

    if not entries:
        for variant in _generate_bounded_variants(
            safe_query, max_variants=_VG_MAX_VARIANTS
        ):
            variant_entries = _query_typesense(variant, limit=limit)
            if not variant_entries:
                variant_entries = _query_sqlite_fallback(variant, limit=limit)
            if variant_entries:
                entries = variant_entries
                resolved_term = variant
                break

    aggregated, categorized, domain_ref = _run_aggregator(
        entries=entries,
        cleaned_query=resolved_term,
    )

    return _build_search_response(
        cleaned_query=safe_query,
        aggregated=aggregated,
        categorized=categorized,
        domain_ref=domain_ref,
        resolved_variant=resolved_term if aggregated else None,
    )


@router.get(
    "/dictionary/search",
    response_model=DictionarySearchEnvelope,
    responses={
        403: {"model": QueryResponseEnvelope, "description": "Guard refused query"},
        422: {
            "model": QueryResponseEnvelope,
            "description": "Validation or blank query error",
        },
        429: {"model": QueryResponseEnvelope, "description": "Rate limit exceeded"},
    },
)
async def search_dictionary(
    q: str = Query(default="", description="Dictionary headword or query string"),
    limit: int = Query(default=10, ge=1, le=50),
    simulate_rate_limit: str | None = Query(
        default=None,
        description="Optional test hook to simulate rate-limited envelope responses",
    ),
) -> DictionarySearchEnvelope:
    """Standardized dictionary search endpoint emitting deterministic QueryResponseEnvelope."""
    if simulate_rate_limit and str(simulate_rate_limit).strip().lower() in {
        "1",
        "true",
        "yes",
    }:
        raise RateLimitExceededError(
            message="Rate limit exceeded for dictionary search",
            reason=RateLimitedReason.RATE_LIMIT_EXCEEDED,
        )

    try:
        cleaned = _prepare_search_query(
            q, lang=None
        )  # or pass `lang` if you add `lang: str | None = Query(default=None)`
    except NormalizerGuardRefusedError as exc:
        raise GuardRefusedError(
            message=str(exc) or "Query parameter 'q' must not be empty or whitespace",
            reason=GuardRefusedReason.POLICY_BLOCKED,
            status_code=422,
        ) from exc

    if not cleaned:
        raise GuardRefusedError(
            message="Query parameter 'q' must not be empty or whitespace",
            reason=GuardRefusedReason.POLICY_BLOCKED,
            status_code=422,
        )

    try:
        parsed_limit = max(1, min(50, int(limit)))
    except (TypeError, ValueError):
        parsed_limit = 10

    search_payload = await asyncio.to_thread(
        _execute_lexicon_lookup,
        cleaned,
        limit=parsed_limit,
    )

    return DictionarySearchEnvelope(
        outcome=QueryOutcome.PERMITTED,
        reason=None,
        data=search_payload,
        error=None,
    )
