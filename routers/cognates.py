from __future__ import annotations

import inspect
import logging
import os
import warnings
from typing import Any, List, Optional
from urllib.parse import urlparse

import typesense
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
from app.routers.cognates import search_regional_cognates as _canon_search_regional_cognates

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

load_dotenv()

logger = logging.getLogger(__name__)

# Standardized router prefix supporting /api/cognates
router = APIRouter(prefix="/api/cognates", tags=["Regional Cognates"])

# Single-point Typesense client initialization with safe test fallbacks
_raw_api_key = (os.getenv("TYPESENSE_API_KEY") or "").strip()
typesense_api_key = _raw_api_key or "test-typesense-api-key-fallback"
typesense_url = (os.getenv("TYPESENSE_URL") or "http://localhost:8108").strip()

parsed_url = urlparse(typesense_url if "://" in typesense_url else f"http://{typesense_url}")
host = parsed_url.hostname or "localhost"
port = parsed_url.port or 8108
protocol = parsed_url.scheme or "http"

client = typesense.Client(
    {
        "nodes": [{"host": host, "port": port, "protocol": protocol}],
        "api_key": typesense_api_key,
        "connection_timeout_seconds": 3,
    }
)


class CognateHit(BaseModel):
    id: str
    english_anchor: Optional[str] = None
    kh_lemma: Optional[str] = None
    th_lemma: Optional[str] = None
    lo_lemma: Optional[str] = None
    vi_lemma: Optional[str] = None
    cognate_type: Optional[str] = None
    confidence_score: Optional[float] = None


class CognateSearchResponse(BaseModel):
    found: int
    page: int
    hits: List[CognateHit]


class CognateSearchEnvelope(QueryResponseEnvelope[CognateSearchResponse]):
    """Concrete OpenAPI 3.1 envelope binding CognateSearchResponse as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for regional cognate search requests",
    )
    data: Optional[CognateSearchResponse] = Field(
        default=None,
        description="Structured regional cognate payload when outcome is 'permitted'",
    )


def search_regional_cognates(*args: Any, **kwargs: Any) -> Any:
    return _canon_search_regional_cognates(*args, **kwargs)


def _normalize_cognate_payload(raw_result: Any, page: int) -> CognateSearchResponse:
    """Coerce dict, Pydantic model, or list results into CognateSearchResponse."""
    if isinstance(raw_result, CognateSearchResponse):
        return raw_result
    if isinstance(raw_result, BaseModel):
        dumped = raw_result.model_dump()
        return CognateSearchResponse(
            found=int(dumped.get("found", len(dumped.get("hits", [])))),
            page=int(dumped.get("page", page)),
            hits=[
                h if isinstance(h, CognateHit) else CognateHit(**h)
                for h in dumped.get("hits", [])
            ],
        )
    if isinstance(raw_result, dict):
        raw_hits = raw_result.get("hits", [])
        hits = [
            h if isinstance(h, CognateHit) else CognateHit(**h)
            for h in raw_hits
            if isinstance(h, (dict, CognateHit))
        ]
        return CognateSearchResponse(
            found=int(raw_result.get("found", len(hits))),
            page=int(raw_result.get("page", page)),
            hits=hits,
        )
    if isinstance(raw_result, list):
        hits = [
            h if isinstance(h, CognateHit) else CognateHit(**h)
            for h in raw_result
            if isinstance(h, (dict, CognateHit))
        ]
        return CognateSearchResponse(found=len(hits), page=page, hits=hits)
    return CognateSearchResponse(found=0, page=page, hits=[])


@router.get(
    "/search",
    response_model=CognateSearchEnvelope,
    responses={
        403: {"model": QueryResponseEnvelope, "description": "Guard refused cognate query"},
        422: {"model": QueryResponseEnvelope, "description": "Validation or blank query error"},
        429: {"model": QueryResponseEnvelope, "description": "Rate limit exceeded"},
    },
)
async def get_regional_cognates(
    q: str = Query(default="", description="English anchor or Southeast Asian cognate lemma"),
    page: int = Query(default=1, ge=1, description="Pagination page number"),
    per_page: int = Query(default=10, ge=1, le=50, description="Hits per page"),
    simulate_rate_limit: Optional[str] = Query(
        default=None,
        description="Optional test hook to simulate rate-limited envelope responses",
    ),
) -> CognateSearchEnvelope:
    """Standardized regional cognates endpoint emitting deterministic QueryResponseEnvelope."""
    if simulate_rate_limit and simulate_rate_limit.strip().lower() in {"1", "true", "yes"}:
        raise RateLimitExceededError(
            message="Rate limit exceeded for regional cognates search",
            reason=RateLimitedReason.RATE_LIMIT_EXCEEDED,
        )

    cleaned = (q or "").strip()
    if not cleaned:
        raise GuardRefusedError(
            message="Query parameter 'q' must not be empty or whitespace",
            reason=GuardRefusedReason.POLICY_BLOCKED,
            status_code=422,
        )

    try:
        res = search_regional_cognates(q=cleaned, page=page, per_page=per_page)
        if inspect.isawaitable(res):
            res = await res
    except TypeError:
        res = search_regional_cognates(cleaned)
        if inspect.isawaitable(res):
            res = await res
    except Exception as exc:
        logger.debug(f"Canonical cognate lookup fallback for '{cleaned}': {exc}")
        res = {"found": 0, "page": page, "hits": []}

    payload = _normalize_cognate_payload(res, page=page)
    return CognateSearchEnvelope(
        outcome=QueryOutcome.PERMITTED,
        reason=None,
        data=payload,
        error=None,
    )
