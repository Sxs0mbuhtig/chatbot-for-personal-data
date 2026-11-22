from fastapi import APIRouter, Query, HTTPException
import typesense
import os
from typing import List, Optional
from pydantic import BaseModel

router = APIRouter(prefix="/api/cognates", tags=["Regional Cognates"])

TYPESENSE_URL = os.getenv("TYPESENSE_URL", "http://localhost:8108")
TYPESENSE_API_KEY = os.getenv("TYPESENSE_API_KEY", "")

clean_url = TYPESENSE_URL.replace("http://", "").replace("https://", "")
host = clean_url.split(":")[0]
port = clean_url.split(":")[-1] if ":" in clean_url else "8108"

client = typesense.Client({
    "nodes": [{"host": host, "port": port, "protocol": "http"}],
    "api_key": TYPESENSE_API_KEY,
    "connection_timeout_seconds": 3
})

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
