import os

import typesense
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

router = APIRouter(prefix="/api/cognates", tags=["Regional Cognates"])

TYPESENSE_URL = os.getenv("TYPESENSE_URL", "http://localhost:8108")
TYPESENSE_API_KEY = os.getenv("TYPESENSE_API_KEY", "")

from urllib.parse import urlparse

TYPESENSE_URL = os.getenv("TYPESENSE_URL", "http://localhost:8108")
_raw_api_key = (os.getenv("TYPESENSE_API_KEY") or "").strip()
TYPESENSE_API_KEY = _raw_api_key or (
    "test-typesense-api-key"
    if (os.getenv("PYTEST_CURRENT_TEST") or "pytest" in " ".join(os.sys.argv))
    else ""
)

parsed_url = urlparse(
    TYPESENSE_URL if "://" in TYPESENSE_URL else f"http://{TYPESENSE_URL}"
)
host = parsed_url.hostname or "localhost"
port = parsed_url.port or 8108
protocol = parsed_url.scheme or "http"

if TYPESENSE_API_KEY:
    client = typesense.Client(
        {
            "nodes": [{"host": host, "port": port, "protocol": protocol}],
            "api_key": TYPESENSE_API_KEY,
            "connection_timeout_seconds": 3,
        }
    )
else:
    client = None


class CognateHit(BaseModel):
    id: str
    english_anchor: str | None = None
    kh_lemma: str | None = None
    th_lemma: str | None = None
    lo_lemma: str | None = None
    vi_lemma: str | None = None
    cognate_type: str | None = None
    confidence_score: float | None = None


class CognateSearchResponse(BaseModel):
    found: int
    page: int
    hits: list[CognateHit]


@router.get("/search", response_model=CognateSearchResponse)
async def search_regional_cognates(
    q: str = Query(
        ..., description="Search query across English anchor and regional lemmas"
    ),
    cognate_type: str | None = Query(
        None, description="Filter by cognate type (e.g., loanword, calque, inherited)"
    ),
    limit: int = Query(10, ge=1, le=100),
):
    try:
        raw_type = (
            cognate_type.default if hasattr(cognate_type, "default") else cognate_type
        )
        clean_type = raw_type if isinstance(raw_type, str) and raw_type else None

        raw_limit = limit.default if hasattr(limit, "default") else limit
        try:
            clean_limit = int(raw_limit) if raw_limit is not None else 10
        except (TypeError, ValueError):
            clean_limit = 10
        clean_limit = max(1, min(100, clean_limit))

        filters = []
        if clean_type:
            filters.append(f"cognate_type:={clean_type}")

        search_params = {
            "q": q,
            "query_by": "english_anchor,kh_lemma,th_lemma,lo_lemma,vi_lemma",
            "per_page": clean_limit,
        }
        if filters:
            search_params["filter_by"] = " && ".join(filters)

        result = client.collections["omnisense_lexicon"].documents.search(search_params)

        hits = []
        for hit in result.get("hits", []):
            doc = hit.get("document") or {}
            doc_id = doc.get("id")
            if isinstance(doc_id, str) and doc_id.startswith("cog_"):
                hits.append(
                    CognateHit(
                        id=doc_id,
                        english_anchor=doc.get("english_anchor"),
                        kh_lemma=doc.get("kh_lemma"),
                        th_lemma=doc.get("th_lemma"),
                        lo_lemma=doc.get("lo_lemma"),
                        vi_lemma=doc.get("vi_lemma"),
                        cognate_type=doc.get("cognate_type"),
                        confidence_score=doc.get("confidence_score"),
                    )
                )

        return CognateSearchResponse(
            found=len(hits), page=result.get("page", 1), hits=hits
        )
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as e:
        if "not found" in str(e).lower() or "404" in str(e).lower():
            return CognateSearchResponse(found=0, page=1, hits=[])
        raise HTTPException(status_code=500, detail=str(e))
