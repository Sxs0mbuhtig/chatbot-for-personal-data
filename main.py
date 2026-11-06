import os
import logging
from typing import Optional
from enum import Enum
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import aiosqlite

from routers.search import router as search_router
from routers.admin import router as admin_router
from routers import etymology
from services.multilingual_lexicon import MultilingualLexiconService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("km_lexicon")

# Initialize global multilingual lexicon service
multilingual_lexicon = MultilingualLexiconService()


class LexiconRegister(str, Enum):
    """Sociolinguistic register classification tiers for Khmer lexicography."""

    ROYAL = "royal"  # រាជសព្ទ
    MONK = "monk"  # សង្ឃសព្ទ
    FORMAL = "formal"  # ផ្លូវការ / Administrative
    COLLOQUIAL = "colloquial"  # ប្រចាំថ្ងៃ / Spoken
    OBSOLETE = "obsolete"  # បុរាណ / Archaic


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Starting km_lexicon engine (Phase 4.3) with Multilingual Lexicon, Etymology Graph & Register Classification support..."
    )
    try:
        test_lookup = multilingual_lexicon.get_translation("computer", "km")
        logger.info(
            f"MultilingualLexiconService active. Test lookup 'computer' -> {test_lookup}"
        )
    except Exception as e:
        logger.error(f"MultilingualLexiconService initialization warning: {e}")
    yield
    logger.info("Shutting down km_lexicon engine...")


app = FastAPI(
    title="km_lexicon Engine",
    description="Khmer Computational Linguistics, 5-Language Multilingual Search, Etymology Graph, & Sociolinguistic Register API",
    version="4.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include core routers
app.include_router(search_router, prefix="/api/v1", tags=["Search"])
app.include_router(admin_router, tags=["Admin"])
app.include_router(etymology.router, prefix="/api/v1", tags=["Etymology Graph"])

if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/")
async def serve_index():
    if os.path.exists("index.html"):
        return FileResponse("index.html")
    elif os.path.exists("static/index.html"):
        return FileResponse("static/index.html")
    return {"message": "km_lexicon API running. Access /docs for API schema."}


@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "phase": 4.3,
        "multilingual_engine": "active",
        "etymology_graph": "active",
        "register_classification": "active",
        "supported_languages": ["en", "km", "th", "lo", "vi"],
    }


@app.get("/api/v1/translate")
async def translate_term(
    term: str = Query(..., description="Term to lookup"),
    target: str = Query("km", description="Target language code"),
    register: Optional[LexiconRegister] = Query(
        None, description="Filter by sociolinguistic register"
    ),
):
    """Direct application-level translation lookup with optional sociolinguistic register filtering."""
    db_path = os.getenv("DB_PATH", "chuon_nath_fts.db")

    # If a register filter is specified, query the SQLite database directly for exact register matches
    if register:
        if os.path.exists(db_path):
            async with aiosqlite.connect(db_path) as db:
                db.row_factory = aiosqlite.Row
                async with db.execute(
                    "SELECT term, definition, language_code, register FROM lexicon WHERE term = ? AND language_code = ? AND register = ?",
                    (term, target, register.value),
                ) as cursor:
                    row = await cursor.fetchone()
                    if row:
                        return {
                            "term": row["term"],
                            "target_language": row["language_code"],
                            "translation": row["definition"],
                            "register": row["register"],
                        }
        raise HTTPException(
            status_code=404,
            detail=f"Term '{term}' not found for target language '{target}' with register '{register.value}'",
        )

    # Default multilingual service lookup if no register filter is applied
    result = multilingual_lexicon.get_translation(term, target)
    if not result:
        raise HTTPException(
            status_code=404,
            detail=f"Term '{term}' not found for target language '{target}'",
        )
    return {"term": term, "target_language": target, "translation": result}


@app.post("/api/v1/multilingual")
async def get_all_translations(payload: dict):
    """Retrieve 5-language translations anchored by English."""
    term = payload.get("term")
    if not term:
        raise HTTPException(status_code=400, detail="Missing 'term' in request body")
    translations = multilingual_lexicon.get_all_translations(term)
    if not translations:
        raise HTTPException(
            status_code=404, detail=f"Term '{term}' not found in multilingual lexicon"
        )
    return {"anchor_term": term, "translations": translations}
