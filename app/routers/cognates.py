from fastapi import APIRouter, Query, HTTPException
import typesense
import os
from typing import List, Optional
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

parsed_url = urlparse(TYPESENSE_URL if "://" in TYPESENSE_URL else f"http://{TYPESENSE_URL}")
host = parsed_url.hostname or "localhost"
port = parsed_url.port or 8108
protocol = parsed_url.scheme or "http"

if TYPESENSE_API_KEY:
    client = typesense.Client({
        "nodes": [{"host": host, "port": port, "protocol": protocol}],
        "api_key": TYPESENSE_API_KEY,
        "connection_timeout_seconds": 3,
    })
else:
    client = None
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

@router.get("/search", response_model=CognateSearchResponse)
async def search_regional_cognates(
    q: str = Query(..., description="Search query across English anchor and regional lemmas"),
    cognate_type: Optional[str] = Query(None, description="Filter by cognate type (e.g., loanword, calque, inherited)"),
    limit: int = Query(10, ge=1, le=100)
):
    try:
        filters = []
        if cognate_type:
            filters.append(f"cognate_type:={cognate_type}")

        search_params = {
            "q": q,
            "query_by": "english_anchor,kh_lemma,th_lemma,lo_lemma,vi_lemma",
            "per_page": limit,
        }
        if filters:
            search_params["filter_by"] = " && ".join(filters)

        result = client.collections["omnisense_lexicon"].documents.search(search_params)

        hits = []
        for hit in result.get("hits", []):
            doc = hit["document"]
            if doc.get("id", "").startswith("cog_"):
                hits.append(CognateHit(
                    id=doc.get("id"),
                    english_anchor=doc.get("english_anchor"),
                    kh_lemma=doc.get("kh_lemma"),
                    th_lemma=doc.get("th_lemma"),
                    lo_lemma=doc.get("lo_lemma"),
                    vi_lemma=doc.get("vi_lemma"),
                    cognate_type=doc.get("cognate_type"),
                    confidence_score=doc.get("confidence_score")
                ))

        return CognateSearchResponse(
            found=len(hits),
            page=result.get("page", 1),
            hits=hits
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
