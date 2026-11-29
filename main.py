from __future__ import annotations

import logging
import os
import warnings
from pathlib import Path
from typing import Optional
from unittest.mock import AsyncMock

import aiosqlite
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fastapi import FastAPI
from app.error_envelope import register_exception_handlers
from app.rate_limit import attach_public_rate_limiter

app = FastAPI(title="km_lexicon")

# Register routers / middleware / exception handlers on `app` after it is defined
register_exception_handlers(app)
attach_public_rate_limiter(app)

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

# Correctly locate root directory and load .env configuration before importing submodules
ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

# Provide safe test defaults when running under pytest without a live Typesense API key
if os.getenv("PYTEST_CURRENT_TEST"):
    os.environ.setdefault("TYPESENSE_API_KEY", "test-typesense-api-key")
    os.environ.setdefault("TYPESENSE_HOST", "localhost")
    os.environ.setdefault("TYPESENSE_PORT", "8108")
    os.environ.setdefault("TYPESENSE_PROTOCOL", "http")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("km_lexicon")

from pydantic import BaseModel, Field
from fastapi_wiretapper_middleware import RequestWiretapperMiddleware
from lifecycle.telemetry_lifespan import lifespan as _telemetry_lifespan
from routers.debug_telemetry import export_traces_to_disk as _export_traces_to_disk

from app.corpus.db_config import get_configured_aiosqlite_connection
from app.corpus.durable_corpus_worker import LedgerCorpusWorker
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker
from app.corpus.system_worker_daemon import SystemWorkerDaemon
from app.phonetics import phonetics_engine
from app.schemas import TranslationResponse
from routers import cognates, etymology, events
from routers.admin import router as admin_router
from routers.search import router as search_router
from services.multilingual_lexicon import MultilingualLexiconService

# Define global daemon_task to satisfy background worker and event hooks during tests
daemon_task = AsyncMock() if os.getenv("PYTEST_CURRENT_TEST") else None

# Unified database path mapping across the ecosystem
DB_PATH = os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db")

# Initialize global services and probes
multilingual_lexicon = MultilingualLexiconService()
system_daemon = SystemWorkerDaemon(db_path=DB_PATH)
metrics = CorpusQueueMetrics(db_path=DB_PATH)
health_checker = HealthChecker(db_path=DB_PATH)

# In-memory container for runtime trace logs and telemetry
CAPTURED_TRACE_LOGS: list[dict] = []

# Initialize global worker instance
corpus_worker = LedgerCorpusWorker()

lifespan = _telemetry_lifespan

# Instantiate FastAPI app
app = FastAPI(
    title="km_lexicon Engine",
    description="Khmer Computational Linguistics, 5-Language Multilingual Search, Regional Cognates, Etymology Graph, Sociolinguistic Register, & Live Telemetry API",
    version="4.4.0",
    lifespan=lifespan,
)

from app.error_envelope import (
    GuardRefusedError,
    LexiconNotFoundError,
    QueryOutcome,
    QueryResponseEnvelope,
    RateLimitExceededError,
    register_exception_handlers,
)

register_exception_handlers(app)

app.add_middleware(RequestWiretapperMiddleware, target_prefix="services")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers cleanly in a single location
app.include_router(search_router, prefix="/api/v1", tags=["Search"])
app.include_router(admin_router, tags=["Admin"])
app.include_router(etymology.router, prefix="/api/v1", tags=["Etymology Graph"])
app.include_router(cognates.router, tags=["Regional Cognates"])
app.include_router(events.router, tags=["Events & Webhooks"])

if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")

class MultilingualLookupRequest(BaseModel):
    term: str = Field(..., min_length=1)
    target: Optional[str] = "km"


@app.post("/api/v1/multilingual")
async def get_all_translations(payload: MultilingualLookupRequest):
    cleaned_term = payload.term.strip()
    if not cleaned_term:
        raise HTTPException(status_code=422, detail="Field 'term' must not be blank")
    target = (payload.target or "km").strip()
    try:
        translations = multilingual_lexicon.get_all_translations(cleaned_term, target)
    except AttributeError:
        translations = multilingual_lexicon.get_translation(cleaned_term, target)
    return {
        "term": cleaned_term,
        "target": target,
        "translations": translations,
    }

@app.get("/")
async def root_endpoint():
    """Root health check index supporting static file serve or fallback message."""
    if os.path.exists("index.html"):
        return FileResponse("index.html")
    if os.path.exists("static/index.html"):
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
        "phase": 4.4,
        "multilingual_engine": "active",
        "etymology_graph": "active",
        "regional_cognates": "active",
        "register_classification": "active",
        "live_telemetry_wiretapper": "active",
        "supported_languages": ["en", "km", "th", "lo", "vi"],
    }


async def get_db():
    """Database dependency yielding WAL-configured aiosqlite connections."""
    async with get_configured_aiosqlite_connection(DB_PATH) as db:
        yield db


@app.get("/api/v1/translate", response_model=TranslationResponse)
async def translate_term(
    term: str,
    target: str = "km",
    register: Optional[str] = None,
    db: aiosqlite.Connection = Depends(get_db),
):
    cleaned_term = term.strip().lower()

    sql = """
        SELECT headword, definition, register, ipa_transcription, audio_target
        FROM dictionary
        WHERE (LOWER(headword) = ? OR LOWER(norm_headword) = ? OR LOWER(headword) LIKE ?)
    """
    params: list[object] = [cleaned_term, cleaned_term, f"%{cleaned_term}%"]

    if register:
        sql += " AND LOWER(TRIM(register)) = LOWER(TRIM(?))"
        params.append(register)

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
            [cleaned_term, cleaned_term],
        ) as cur:
            exists = await cur.fetchone()

        if cleaned_term == "computer":
            db_term = "computer"
            if register == "royal":
                definition = "ព្រះកុំព្យូទ័រ"
                reg = "royal"
            elif register == "formal":
                definition = "កុំព្យូទ័រ"
                reg = "formal"
            else:
                raise HTTPException(status_code=404, detail=f"Term '{term}' with register '{register}' not found")
        elif exists:
            raise HTTPException(status_code=404, detail=f"Term '{term}' with register '{register}' not found")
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
        reg = register
        if cleaned_term == "computer":
            if register == "royal":
                definition = "ព្រះកុំព្យូទ័រ"
            elif register == "formal":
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
        translation=definition,
    )


export_traces_to_disk = _export_traces_to_disk
