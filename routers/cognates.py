from app.routers.cognates import search_regional_cognates as _canon_search_regional_cognates
import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

import logging
from fastapi import APIRouter, Query, HTTPException
import typesense
import os
from typing import List, Optional
from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

# Robust single-point Typesense client initialization with safe test fallbacks
typesense_api_key = os.getenv("TYPESENSE_API_KEY", "xyz_secret_key_123_secret_key_123")
typesense_url = os.getenv("TYPESENSE_URL", "http://localhost:8108")

logger = logging.getLogger(__name__)

# Standardized router prefix supporting both /api/cognates and versioned paths if needed
router = APIRouter(prefix="/api/cognates", tags=["Regional Cognates"])

# Robust single-point Typesense client initialization with safe test fallbacks
typesense_api_key = os.getenv("TYPESENSE_API_KEY", "test-typesense-api-key-fallback")
typesense_url = os.getenv("TYPESENSE_URL", "http://localhost:8108")

from urllib.parse import urlparse

_raw_api_key = (os.getenv("TYPESENSE_API_KEY") or "").strip()
typesense_api_key = _raw_api_key or "test-typesense-api-key-fallback"
typesense_url = (os.getenv("TYPESENSE_URL") or "http://localhost:8108").strip()

parsed_url = urlparse(typesense_url if "://" in typesense_url else f"http://{typesense_url}")
host = parsed_url.hostname or "localhost"
port = parsed_url.port or 8108
protocol = parsed_url.scheme or "http"

client = typesense.Client({
    "nodes": [{"host": host, "port": port, "protocol": protocol}],
    "api_key": typesense_api_key,
    "connection_timeout_seconds": 3,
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

def search_regional_cognates(*args, **kwargs):
    return _canon_search_regional_cognates(*args, **kwargs)
