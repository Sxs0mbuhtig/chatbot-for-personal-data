# routers/search.py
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
from typing import Any, Dict, List, Optional, Set, Tuple

from dotenv import load_dotenv
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.error_envelope import (
    GuardRefusedError,
    GuardRefusedReason,
    QueryOutcome,
    QueryResponseEnvelope,
    RateLimitExceededError,
    RateLimitedReason,
)
from khmer_normalizer import clean_khmer_text as normalize_khmer
from khmer_normalizer import sanitize_khmer_punctuation
from schemas.search import EducationalCard, SearchResponse
from services.lexicon_aggregator import aggregate_entry_results

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=False)

logger = logging.getLogger("km_lexicon.routers.search")
router = APIRouter(tags=["Search Engine"])

_TS_COLLECTION_NAME = os.getenv("TYPESENSE_COLLECTION", "km_lexicon_entries")
_TS_COLLECTION_CACHE_TTL_SECONDS = float(os.getenv("TYPESENSE_COLLECTION_TTL", "30.0"))
_ts_collection_state: Dict[str, Tuple[bool, float]] = {}

DB_PATH = os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db")
LOG_FILE = os.getenv("MISSING_LEXICON_LOG_FILE", "missing_lexicon_audit.log")
AUDIT_UNMATCHED_ENABLED = os.getenv("AUDIT_UNMATCHED_QUERIES", "true").strip().lower() in {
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
_TABLE_COLUMNS_CACHE: Dict[Tuple[str, str], Set[str]] = {}
_CACHE_LOCK = threading.Lock()
_LOG_DIR_INITIALIZED = False


class DictionarySearchEnvelope(QueryResponseEnvelope[SearchResponse]):
    """Concrete OpenAPI 3.1 response envelope binding SearchResponse as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for dictionary search requests",
    )
    data: Optional[SearchResponse] = Field(
        default=None,
        description="Structured dictionary search payload when outcome is 'permitted'",
    )


def _sanitize_search_query(raw_query: str) -> str:
    """Strip unsafe SQL/script/path/control fragments from a normalized query string."""
    cleaned = _UNSAFE_FRAGMENT_RE.sub("", raw_query or "")
    return cleaned.strip()


def _init_typesense_client() -> Any:
    """Initialize Typesense client safely without raising ConfigError on empty/missing keys."""
    raw_key = (os.getenv("TYPESENSE_API_KEY") or "").strip()
    if not raw_key and (os.getenv("PYTEST_CURRENT_TEST") or "pytest" in " ".join(sys.argv)):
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
    except Exception as exc:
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
            _ts_collection_state[collection_name] = (True, now + _TS_COLLECTION_CACHE_TTL_SECONDS)
        return True
    except Exception as exc:
        logger.debug("Typesense collection '%s' not ready yet: %s", collection_name, exc)
        with _CACHE_LOCK:
            _ts_collection_state[collection_name] = (False, now + _TS_COLLECTION_CACHE_TTL_SECONDS)
        return False


def _invalidate_typesense_collection_cache(collection_name: str) -> None:
    """Invalidate cached collection state when a search hits a missing-collection error."""
    with _CACHE_LOCK:
        _ts_collection_state.pop(collection_name, None)


def _get_dictionary_columns(conn: sqlite3.Connection, db_key: str) -> Set[str]:
    """Return cached column names for the `dictionary` table."""
    cache_key = (db_key, "dictionary")
    with _CACHE_LOCK:
        cached = _TABLE_COLUMNS_CACHE.get(cache_key)
        if cached is not None:
            return cached

    rows = conn.execute("PRAGMA table_info(dictionary)").fetchall()
    cols = {row["name"] for row in rows if "name" in row.keys()}
    with _CACHE_LOCK:
        _TABLE_COLUMNS_CACHE[cache_key] = cols
    return cols


def _normalize_typesense_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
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
        except Exception:
            pass
    return normalized


def _query_typesense(cleaned_query: str, limit: int) -> List[Dict[str, Any]]:
    """Query Typesense collection if ready, falling back cleanly on error."""
    if not cleaned_query or not _typesense_collection_ready(typesense_client, _TS_COLLECTION_NAME):
        return []

    try:
        search_result = typesense_client.collections[_TS_COLLECTION_NAME].documents.search(
            {
                "q": cleaned_query,
                "query_by": "canonical_headword,all_definitions_km,all_definitions_en",
                "per_page": limit,
            }
        )
        hits: List[Dict[str, Any]] = []
        for hit in search_result.get("hits", []):
            doc = hit.get("document", {})
            if isinstance(doc, dict):
                hits.append(_normalize_typesense_doc(doc))
        return hits
    except Exception as exc:
        msg = str(exc).lower()
        if "404" in msg or "not found" in msg:
            _invalidate_typesense_collection_cache(_TS_COLLECTION_NAME)
        logger.debug("Typesense lookup fallback to SQLite for '%s': %s", cleaned_query, exc)
        return []


def _query_sqlite_fallback(cleaned_query: str, limit: int) -> List[Dict[str, Any]]:
    """Query SQLite dictionary table with schema-safe column selection and deterministic ordering."""
    if not cleaned_query:
        return []

    db_path = Path(DB_PATH)
    if not db_path.exists():
        return []

    resolved_key = str(db_path.resolve())
    try:
        with sqlite3.connect(resolved_key, timeout=5.0) as conn:
            conn.row_factory = sqlite3.Row
            cols = _get_dictionary_columns(conn, resolved_key)
            desired_cols = [
                c
                for c in ("headword", "definition", "pos", "register", "ipa_transcription")
                if c in cols
            ]
            if not desired_cols or "headword" not in cols:
                return []

            has_norm = "norm_headword" in cols
            select_clause = ", ".join(desired_cols)

            predicates = ["headword = ?"]
            params: List[Any] = [cleaned_query]
            if has_norm:
                predicates.append("norm_headword = ?")
                params.append(cleaned_query)
            predicates.append("headword LIKE ?")
            params.append(f"{cleaned_query}%")

            if has_norm:
                order_clause = (
                    "CASE WHEN headword = ? THEN 0 "
                    "WHEN norm_headword = ? THEN 1 "
                    "ELSE 2 END, headword ASC"
                )
                order_params: List[Any] = [cleaned_query, cleaned_query]
            else:
                order_clause = "CASE WHEN headword = ? THEN 0 ELSE 2 END, headword ASC"
                order_params = [cleaned_query]

            sql = (
                f"SELECT {select_clause} FROM dictionary "
                f"WHERE ({' OR '.join(predicates)}) "
                f"ORDER BY {order_clause} LIMIT ?"
            )
            rows = conn.execute(sql, params + order_params + [limit]).fetchall()
            return [dict(row) for row in rows]
    except Exception as exc:
        logger.warning("SQLite dictionary lookup error for '%s': %s", cleaned_query, exc)
        return []


def _run_aggregator(
    entries: List[Dict[str, Any]],
    cleaned_query: str,
) -> Tuple[List[Any], Dict[str, List[Any]], Optional[Dict[str, Any]]]:
    """Adapt aggregate_entry_results output across list or structured dict return shapes."""
    categorized: Dict[str, List[Any]] = {}
    domain_ref: Optional[Dict[str, Any]] = None

    if not entries:
        return [], categorized, domain_ref

    try:
        raw_agg = aggregate_entry_results(entries, cleaned_query)
    except TypeError:
        raw_agg = aggregate_entry_results(entries)
    except Exception as exc:
        logger.debug("Aggregator fallback to raw entries for '%s': %s", cleaned_query, exc)
        return entries, categorized, domain_ref

    if isinstance(raw_agg, list):
        return raw_agg, categorized, domain_ref

    if isinstance(raw_agg, dict):
        if isinstance(raw_agg.get("domain_knowledge"), dict):
            domain_ref = raw_agg["domain_knowledge"]
        for key in ("jewelry_compounds", "hardware_compounds", "military_compounds", "base_meanings"):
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
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    _LOG_DIR_INITIALIZED = True
        ts = datetime.now(timezone.utc).isoformat()
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] UNMATCHED_QUERY: {cleaned_query}\n")
    except Exception as exc:
        logger.debug("Unmatched query audit write skipped for '%s': %s", cleaned_query, exc)


def _build_educational_card(
    cleaned_query: str,
    aggregated: List[Any],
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
        register_label = str(register_raw).strip() if register_raw else "ទូទៅ (វចនានុក្រមជួន ណាត)"
        historical_km = (
            f"ពាក្យ «{cleaned_query}» មានកំណត់ត្រាក្នុងវចនានុក្រមខ្មែរ សម្ដេចព្រះសង្ឃរាជ ជួន ណាត។"
        )
    else:
        register_label = "ពាក្យថ្មី / រង់ចាំការពិនិត្យ"
        historical_km = (
            f"ពាក្យ «{cleaned_query}» មិនទាន់មានក្នុងវចនានុក្រមជួន ណាត នៅឡើយទេ ហើយត្រូវបានបញ្ជូនទៅក្នុងជួរវិភាគ។"
        )

    return EducationalCard(
        title_km=cleaned_query,
        register_label_km=register_label,
        historical_context_km=historical_km,
        is_chuon_nath_official=is_official,
    )


def _build_search_response(
    cleaned_query: str,
    aggregated: List[Any],
    categorized: Dict[str, List[Any]],
    domain_ref: Optional[Dict[str, Any]],
) -> SearchResponse:
    """Construct SearchResponse with exact required and enriched fields from schemas/search.py."""
    total_count = len(aggregated)
    is_official = total_count > 0
    status_val = "exact_match" if is_official else "unmatched_queued"

    if not is_official:
        _record_unmatched_query(cleaned_query)

    card = _build_educational_card(
        cleaned_query=cleaned_query,
        aggregated=aggregated,
        is_official=is_official,
    )

    return SearchResponse(
        query=cleaned_query,
        grapheme_count=len(cleaned_query),
        status=status_val,
        is_official_chuon_nath=is_official,
        total=total_count,
        resolved_variant=cleaned_query if is_official else None,
        educational_card=card,
        results=aggregated,
        categorized_compounds=categorized,
        military_reference=domain_ref,
    )


def _execute_lexicon_lookup(
    cleaned_query: str,
    limit: int = 10,
) -> SearchResponse:
    """Resolve dictionary entries from Typesense or SQLite fallback into SearchResponse."""
    safe_query = _sanitize_search_query(cleaned_query)
    entries = _query_typesense(safe_query, limit=limit)
    if not entries:
        entries = _query_sqlite_fallback(safe_query, limit=limit)

    aggregated, categorized, domain_ref = _run_aggregator(
        entries=entries,
        cleaned_query=safe_query,
    )

    return _build_search_response(
        cleaned_query=safe_query,
        aggregated=aggregated,
        categorized=categorized,
        domain_ref=domain_ref,
    )


@router.get(
    "/dictionary/search",
    response_model=DictionarySearchEnvelope,
    responses={
        403: {"model": QueryResponseEnvelope, "description": "Guard refused query"},
        422: {"model": QueryResponseEnvelope, "description": "Validation or blank query error"},
        429: {"model": QueryResponseEnvelope, "description": "Rate limit exceeded"},
    },
)
async def search_dictionary(
    q: str = Query(default="", description="Dictionary headword or query string"),
    limit: int = Query(default=10, ge=1, le=50),
    simulate_rate_limit: Optional[str] = Query(
        default=None,
        description="Optional test hook to simulate rate-limited envelope responses",
    ),
) -> DictionarySearchEnvelope:
    """Standardized dictionary search endpoint emitting deterministic QueryResponseEnvelope."""
    if simulate_rate_limit and simulate_rate_limit.strip().lower() in {"1", "true", "yes"}:
        raise RateLimitExceededError(
            message="Rate limit exceeded for dictionary search",
            reason=RateLimitedReason.RATE_LIMIT_EXCEEDED,
        )

    sanitized = sanitize_khmer_punctuation(q or "")
    cleaned = normalize_khmer(sanitized).strip()
    if not cleaned:
        raise GuardRefusedError(
            message="Query parameter 'q' must not be empty or whitespace",
            reason=GuardRefusedReason.POLICY_BLOCKED,
            status_code=422,
        )

    search_payload = await asyncio.to_thread(
        _execute_lexicon_lookup,
        cleaned,
        limit=limit,
    )
    return DictionarySearchEnvelope(
        outcome=QueryOutcome.PERMITTED,
        reason=None,
        data=search_payload,
        error=None,
    )
