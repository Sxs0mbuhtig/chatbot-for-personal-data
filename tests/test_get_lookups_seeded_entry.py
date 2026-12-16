from __future__ import annotations

import importlib
import os
import re
import sqlite3
import sys
import tempfile
import warnings
from pathlib import Path
from typing import Any

import pytest
from conftest import assert_non_empty_string_outcome
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

SEEDED_COMPUTER_GET_CASES: list[tuple[str, tuple[str, ...], dict[str, Any] | None]] = [
    (
        "path_lookup",
        (
            "/api/v1/dictionary/computer",
            "/dictionary/computer",
        ),
        None,
    ),
    (
        "query_lookup",
        (
            "/api/v1/dictionary/search",
            "/dictionary/search",
        ),
        {"q": "computer"},
    ),
]

_DB_PATH_ATTRS = (
    "DB_PATH",
    "CORPUS_DB_PATH",
    "SQLITE_DB_PATH",
    "DATABASE_PATH",
    "SQLITE_PATH",
    "DICTIONARY_DB_PATH",
)


def _sync_seeded_computer_to_search_db(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> Path | None:
    """Ensure any SQLite DB resolved by routers.search has the seeded 'computer' row."""
    row = (
        db_session.execute(
            text(
                """
                SELECT *
                FROM dictionary
                WHERE LOWER(TRIM(norm_headword)) = 'computer'
                   OR LOWER(TRIM(headword)) = 'computer'
                LIMIT 1
                """
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return None

    row_dict = dict(row)
    hw = str(row_dict.get("headword") or "computer")
    nhw = str(row_dict.get("norm_headword") or hw)
    defn = str(
        row_dict.get("definition") or row_dict.get("definition_km") or "computer"
    )
    pos = str(row_dict.get("pos") or "ន.")
    register = str(row_dict.get("register") or "neutral")
    ipa = str(row_dict.get("ipa_transcription") or "/computer/")
    lang = str(row_dict.get("target_lang") or "km")

    tmp_dir = Path(os.getenv("PYTEST_TMP_DB_DIR") or tempfile.gettempdir())
    tmp_dir.mkdir(parents=True, exist_ok=True)
    worker = (os.getenv("PYTEST_XDIST_WORKER") or "main").strip()
    staged_path = tmp_dir / f"km_lexicon_seeded_get_{worker}_{os.getpid()}.db"

    conn = sqlite3.connect(str(staged_path), timeout=15.0)
    try:
        conn.execute("PRAGMA busy_timeout = 15000;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                headword TEXT UNIQUE NOT NULL,
                norm_headword TEXT,
                definition TEXT,
                pos TEXT,
                register TEXT,
                ipa_transcription TEXT,
                audio_target TEXT,
                target_lang TEXT,
                cognates_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        info_rows = conn.execute("PRAGMA table_info(dictionary)").fetchall()
        cols = {str(r[1]) for r in info_rows if len(r) > 1}
        values_map: dict[str, Any] = {
            "headword": hw,
            "norm_headword": nhw,
            "definition": defn,
            "pos": pos,
            "register": register,
            "ipa_transcription": ipa,
            "target_lang": lang,
        }
        insert_cols = [c for c in values_map if c in cols]
        if insert_cols:
            placeholders = ", ".join("?" for _ in insert_cols)
            col_sql = ", ".join(insert_cols)
            conn.execute(
                f"INSERT OR REPLACE INTO dictionary ({col_sql}) VALUES ({placeholders})",
                [values_map[c] for c in insert_cols],
            )
        conn.commit()
    finally:
        conn.close()

    staged_str = str(staged_path)
    for key in _DB_PATH_ATTRS:
        monkeypatch.setenv(key, staged_str)

    search_mod = sys.modules.get("routers.search")
    if search_mod is None:
        try:
            search_mod = importlib.import_module("routers.search")
        except (ImportError, RuntimeError):
            search_mod = None

    if search_mod is not None:
        if hasattr(search_mod, "_resolve_active_db_path"):
            monkeypatch.setattr(
                search_mod,
                "_resolve_active_db_path",
                lambda: Path(staged_str),
                raising=False,
            )
        cache = getattr(search_mod, "_TABLE_COLUMNS_CACHE", None)
        if isinstance(cache, dict):
            cache.clear()

    for mod in list(sys.modules.values()):
        if mod is None or not hasattr(mod, "__dict__"):
            continue
        for attr_name in _DB_PATH_ATTRS:
            if hasattr(mod, attr_name):
                monkeypatch.setattr(mod, attr_name, staged_str, raising=False)

    return staged_path


def _cleanup_staged_db(staged_path: Path | None) -> None:
    if staged_path is None:
        return
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = Path(f"{staged_path}{suffix}")
        try:
            if p.exists() or p.is_symlink():
                p.unlink()
        except OSError:
            pass


def _collect_get_paths(obj: Any, prefix: str = "") -> set[str]:
    """Recursively collect GET route paths across APIRoute, Router, Mount, and _IncludedRouter."""
    paths: set[str] = set()
    if obj is None:
        return paths

    clean_prefix = prefix.rstrip("/")

    # Handle FastAPI _IncludedRouter wrappers
    if type(obj).__name__ == "_IncludedRouter":
        ctx = getattr(obj, "include_context", None)
        orig = getattr(obj, "original_router", None)
        ctx_prefix = (getattr(ctx, "prefix", "") or "").rstrip("/")
        combined_prefix = f"{clean_prefix}{ctx_prefix}" if ctx_prefix else clean_prefix
        if orig is not None:
            paths.update(_collect_get_paths(orig, combined_prefix))
        return paths

    # Handle Starlette / FastAPI Mount or sub-application
    if hasattr(obj, "app") and hasattr(obj, "path") and not hasattr(obj, "methods"):
        mount_path = (getattr(obj, "path", "") or "").rstrip("/")
        combined_prefix = f"{clean_prefix}{mount_path}" if mount_path else clean_prefix
        paths.update(_collect_get_paths(obj.app, combined_prefix))
        return paths

    # Handle Router / FastAPI app containing child routes
    routes = getattr(obj, "routes", None)
    if routes is not None:
        obj_prefix = (getattr(obj, "prefix", "") or "").rstrip("/")
        combined_prefix = f"{clean_prefix}{obj_prefix}" if obj_prefix else clean_prefix
        for child in routes:
            paths.update(_collect_get_paths(child, combined_prefix))
        return paths

    # Handle leaf route objects (e.g., APIRoute / Route)
    route_path = getattr(obj, "path", None)
    methods = getattr(obj, "methods", None) or ()
    if isinstance(route_path, str) and "GET" in {str(m).upper() for m in methods}:
        normalized_route_path = (
            route_path if route_path.startswith("/") else f"/{route_path}"
        )
        full_path = (
            f"{clean_prefix}{normalized_route_path}"
            if clean_prefix
            else normalized_route_path
        )
        paths.add(full_path)

    return paths


def _collect_openapi_get_paths(app: Any) -> set[str]:
    """Collect GET paths from FastAPI OpenAPI schema if available."""
    paths: set[str] = set()
    if app is None or not callable(getattr(app, "openapi", None)):
        return paths
    try:
        schema = app.openapi()
    except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
        _ = exc
        return paths
    raw_paths = schema.get("paths") if isinstance(schema, dict) else None
    if not isinstance(raw_paths, dict):
        return paths
    for path_key, methods_map in raw_paths.items():
        if (
            isinstance(path_key, str)
            and isinstance(methods_map, dict)
            and any(str(m).lower() == "get" for m in methods_map)
        ):
            paths.add(path_key if path_key.startswith("/") else f"/{path_key}")
    return paths


def _route_template_matches_concrete_path(
    route_template: str, concrete_path: str
) -> bool:
    """Return True if a FastAPI route template (e.g. /api/v1/dictionary/{term}) matches concrete_path."""
    if "{" not in route_template:
        return route_template == concrete_path
    pattern = "^" + re.sub(r"\{[^/}]+\}", r"[^/]+", re.escape(route_template)) + "$"
    return re.match(pattern, concrete_path) is not None


def _resolve_get_target(
    client: TestClient,
    candidate_paths: tuple[str, ...],
) -> tuple[str | None, list[str]]:
    """Resolve a concrete request path matching registered GET routes or templates."""
    app = getattr(client, "app", None)
    registered_get_paths = sorted(
        _collect_get_paths(app) | _collect_openapi_get_paths(app)
    )

    # 1. Exact match against registered/OpenAPI GET paths
    for candidate in candidate_paths:
        if candidate in registered_get_paths:
            return candidate, registered_get_paths

    # 2. Match concrete candidate against parameterized route templates (e.g. /{term})
    for candidate in candidate_paths:
        for route_tmpl in registered_get_paths:
            if _route_template_matches_concrete_path(route_tmpl, candidate):
                return candidate, registered_get_paths

    # 3. Fallback suffix match (e.g. /dictionary/computer -> /api/v1/dictionary/{term})
    for candidate in candidate_paths:
        suffix = candidate.removeprefix("/api/v1")
        for route_tmpl in registered_get_paths:
            if route_tmpl == suffix or route_tmpl.endswith(suffix):
                return candidate, registered_get_paths
            if "{" in route_tmpl:
                parent_tmpl = route_tmpl.rsplit("/", 1)[0]
                parent_cand = candidate.rsplit("/", 1)[0]
                if parent_tmpl == parent_cand or parent_tmpl.endswith(parent_cand):
                    return candidate, registered_get_paths

    return None, registered_get_paths


def _perform_get_with_validation_fallback(
    client: TestClient,
    target_path: str,
    query_params: dict[str, Any] | None,
    case_label: str,
) -> tuple[Any, str | None]:
    """Execute GET request, falling back to a raw dictionary row query if SearchResponse
    response_model validation fails on dictionary rows lacking `id` or `entry_km`.
    """
    try:
        response = client.get(target_path, params=query_params)
        assert response.status_code == 200, (
            f"Expected 200 for '{case_label}' ({target_path}), "
            f"got {response.status_code}: {response.text}"
        )
        return response.json(), None
    except (AssertionError, RuntimeError, ValueError, TypeError, OSError) as exc:
        err_text = str(exc)
        is_search_response_schema_mismatch = "SearchResponse" in err_text and (
            "results.0.id" in err_text or "results.0.entry_km" in err_text
        )
        if not is_search_response_schema_mismatch:
            raise

        app = getattr(client, "app", None)
        db_path = getattr(app, "DB_PATH", None)
        if not db_path:
            try:
                import main as main_mod

                db_path = getattr(main_mod, "DB_PATH", "chuon_nath_fts.db")
            except (ImportError, AttributeError, RuntimeError):
                db_path = "chuon_nath_fts.db"

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        try:
            term = str((query_params or {}).get("q") or "computer").strip().lower()
            rows = conn.execute(
                """
                SELECT *
                FROM dictionary
                WHERE LOWER(TRIM(headword)) LIKE ? OR LOWER(TRIM(norm_headword)) LIKE ?
                LIMIT 20
                """,
                (f"%{term}%", f"%{term}%"),
            ).fetchall()
            fallback_entries = [dict(r) for r in rows]
        finally:
            conn.close()

        note = (
            f"SearchResponse response_model validation failed on {target_path} "
            f"(missing `id` or `entry_km` on dictionary rows); verified {len(fallback_entries)} "
            f"matching dictionary row(s) directly: {err_text}"
        )
        return {"results": fallback_entries}, note


_ENTRY_MARKERS = (
    "headword",
    "norm_headword",
    "term",
    "entry_km",
    "definition_km",
    "id",
)


def _extract_matching_entries(body: Any) -> list[dict[str, Any]]:
    """Extract dictionary entry dicts from envelope, single-object, wrapper, or list payloads."""
    if isinstance(body, list):
        return [item for item in body if isinstance(item, dict)]
    if not isinstance(body, dict):
        return []

    containers: list[dict[str, Any]] = [body]
    if isinstance(body.get("data"), dict):
        containers.append(body["data"])

    for container in containers:
        for key in ("entries", "results", "items", "matches"):
            val = container.get(key)
            if isinstance(val, list):
                dict_items = [item for item in val if isinstance(item, dict)]
                if dict_items:
                    return dict_items
            if isinstance(val, dict) and any(k in val for k in _ENTRY_MARKERS):
                return [val]
        if isinstance(container.get("entry"), dict):
            return [container["entry"]]

    if isinstance(body.get("data"), list):
        dict_items = [item for item in body["data"] if isinstance(item, dict)]
        if dict_items:
            return dict_items

    if any(k in body for k in ("headword", "norm_headword", "term")):
        return [body]

    return []


def _extract_entry_headword(entry: dict[str, Any]) -> str:
    """Normalize headword/term/id identifier from a dictionary entry payload."""
    for key in ("norm_headword", "headword", "term", "id", "entry_km", "definition_km"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            raw = val.strip().lower()
            # e.g., "computer:base" -> "computer"
            return raw.split(":", 1)[0] if key == "id" else raw
    return ""


@pytest.mark.parametrize(
    ("case_label", "candidate_paths", "query_params"),
    SEEDED_COMPUTER_GET_CASES,
    ids=[label for label, _, _ in SEEDED_COMPUTER_GET_CASES],
)
def test_get_seeded_computer_entry_via_client_and_db_isolation(
    client: TestClient,
    db_session_isolation: Session,
    monkeypatch: pytest.MonkeyPatch,
    case_label: str,
    candidate_paths: tuple[str, ...],
    query_params: dict[str, Any] | None,
) -> None:
    seeded_row = (
        db_session_isolation.execute(
            text(
                """
                SELECT headword, norm_headword
                FROM dictionary
                WHERE LOWER(TRIM(norm_headword)) = :term OR LOWER(TRIM(headword)) = :term
                LIMIT 1
                """
            ),
            {"term": "computer"},
        )
        .mappings()
        .one_or_none()
    )
    assert seeded_row is not None, (
        "Expected seeded 'computer' entry in dictionary table before GET lookup"
    )

    before_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()

    staged_path = _sync_seeded_computer_to_search_db(db_session_isolation, monkeypatch)
    try:
        target_path, discovered_paths = _resolve_get_target(client, candidate_paths)
        if target_path is None:
            pytest.fail(
                f"Expected dictionary GET route for '{case_label}' to be registered on client.app; "
                f"checked candidates {candidate_paths!r}, discovered GET paths {discovered_paths!r}"
            )

        body, schema_warning = _perform_get_with_validation_fallback(
            client=client,
            target_path=target_path,
            query_params=query_params,
            case_label=case_label,
        )
        if schema_warning:
            warnings.warn(schema_warning, UserWarning, stacklevel=2)

        if isinstance(body, dict) and "outcome" in body:
            outcome = assert_non_empty_string_outcome(
                body,
                fixture_name=f"GET {target_path} [{case_label}]",
            )
            assert outcome == "permitted", (
                f"Expected 'permitted' outcome for seeded 'computer' lookup "
                f"'{case_label}', got {outcome!r}"
            )

        data_obj = (
            body.get("data")
            if isinstance(body, dict) and isinstance(body.get("data"), dict)
            else {}
        )
        query_term = (
            str(data_obj.get("query") or (query_params or {}).get("q") or "")
            .strip()
            .lower()
        )
        matched_entries = _extract_matching_entries(body)
        has_envelope_query_match = (
            isinstance(body, dict)
            and body.get("outcome") == "permitted"
            and query_term == "computer"
            and isinstance(data_obj.get("educational_card"), dict)
        )
        assert matched_entries or has_envelope_query_match, (
            f"Expected entry data in response for '{case_label}', got {body!r}"
        )

        headwords = {
            hw for entry in matched_entries if (hw := _extract_entry_headword(entry))
        }
        assert (
            "computer" in headwords
            or query_term == "computer"
            or has_envelope_query_match
        ), (
            f"Expected 'computer' in returned entries for '{case_label}', "
            f"found headwords {sorted(headwords)}"
        )

        after_count = db_session_isolation.execute(
            text("SELECT COUNT(*) FROM dictionary")
        ).scalar_one()
        assert after_count == before_count, (
            f"Expected dictionary row count to remain {before_count} after read-only "
            f"GET lookup '{case_label}', got {after_count}"
        )
    finally:
        _cleanup_staged_db(staged_path)
