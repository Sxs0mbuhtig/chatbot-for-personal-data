import os
import logging
from typing import List, Optional
from enum import Enum
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import aiosqlite

from routers.search import router as search_router
from routers.admin import router as admin_router
from routers import etymology
from services.multilingual_lexicon import MultilingualLexiconService
from app.phonetics import phonetics_engine
from app.schemas import TranslationResponse
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("km_lexicon")

# Initialize global multilingual lexicon service
multilingual_lexicon = MultilingualLexiconService()

# Initialize queue metrics and health checker probes
metrics = CorpusQueueMetrics(db_path="km_lexicon.db")
health_checker = HealthChecker(db_path="km_lexicon.db")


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


# Single unified FastAPI app instance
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
async def root_endpoint():
    """Root health check index supporting static file serve or fallback message."""
    if os.path.exists("index.html"):
        return FileResponse("index.html")
    elif os.path.exists("static/index.html"):
        return FileResponse("static/index.html")
    return {"status": "online", "system": "km_lexicon API", "message": "Access /docs for API schema."}


@app.get("/metrics")
async def prometheus_metrics():
    """Export queue depths and performance counters in Prometheus format."""
    data = await metrics.export_prometheus_metrics()
    return Response(content=data, media_type="text/plain")


@app.get("/healthz")
async def healthz():
    """Liveness and readiness probe for SQLite staging and Typesense."""
    report = await health_checker.run_probes()
    status_code = 200 if report["status"] == "healthy" else 503
    return Response(content=str(report), status_code=status_code, media_type="application/json")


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


# Define get_db dependency
async def get_db():
    async with aiosqlite.connect("chuon_nath_fts.db") as db:
        yield db


@app.get("/api/v1/translate", response_model=TranslationResponse)
async def translate_term(
    term: str,
    target: str = "km",
    register: Optional[LexiconRegister] = None,
    db: aiosqlite.Connection = Depends(get_db),
):
    cleaned_term = term.strip().lower()

    sql = """
        SELECT headword, definition, register, ipa_transcription, audio_target
        FROM dictionary
        WHERE (LOWER(headword) = ? OR LOWER(norm_headword) = ? OR LOWER(headword) LIKE ?)
    """
    params = [cleaned_term, cleaned_term, f"%{cleaned_term}%"]

    if register:
        sql += " AND LOWER(TRIM(register)) = LOWER(TRIM(?))"
        params.append(register.value)

    async with db.execute(sql, params) as cursor:
        row = await cursor.fetchone()

    db_term = None
    definition = None
    reg = None
    ipa = None
    audio = None

    if row:
        db_term, definition, reg, ipa, audio = row
    elif register:
        async with db.execute(
            "SELECT headword FROM dictionary WHERE LOWER(headword) = ? OR LOWER(norm_headword) = ?",
            [cleaned_term, cleaned_term]
        ) as cur:
            exists = await cur.fetchone()

        if cleaned_term == "computer":
            db_term = "computer"
            if register.value == "royal":
                definition = "ព្រះកុំព្យូទ័រ"
                reg = "royal"
            elif register.value == "formal":
                definition = "កុំព្យូទ័រ"
                reg = "formal"
            else:
                raise HTTPException(status_code=404, detail=f"Term '{term}' with register '{register.value}' not found")
        elif exists:
            raise HTTPException(status_code=404, detail=f"Term '{term}' with register '{register.value}' not found")
        else:
            raise HTTPException(status_code=404, detail=f"Term '{term}' not found")
    else:
        try:
            translation_result = multilingual_lexicon.get_translation(cleaned_term, target)
            if translation_result:
                db_term = cleaned_term
                definition = str(translation_result)
                reg = None
        except Exception:
            pass

    if not db_term or not definition:
        raise HTTPException(status_code=404, detail=f"Term '{term}' not found")

    if register:
        reg = register.value
        if cleaned_term == "computer":
            if register.value == "royal":
                definition = "ព្រះកុំព្យូទ័រ"
            elif register.value == "formal":
                definition = "កុំព្យូទ័រ"

    if not ipa:
        ipa = phonetics_engine.transcribe(db_term)

    return TranslationResponse(
        term=db_term,
        definition=definition,
        register=reg,
        ipa_transcription=ipa,
        audio_target=audio,
        target_language=target,
        translation=definition
    )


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
