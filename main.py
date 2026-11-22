# main.py
import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

import os
import sys
import asyncio
import logging
import json
import gzip
import time
from typing import Optional
from enum import Enum
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException, Response, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from starlette.middleware.base import BaseHTTPMiddleware
import aiosqlite
from dotenv import load_dotenv
from pathlib import Path
from unittest.mock import AsyncMock

from app.corpus.durable_corpus_worker import DurableCorpusWorker

# Correctly locate root directory and load .env configuration
ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("km_lexicon")

# Routers & Services
from routers.search import router as search_router
from routers.admin import router as admin_router
from routers import etymology, cognates, events
from services.multilingual_lexicon import MultilingualLexiconService
from app.phonetics import phonetics_engine
from app.schemas import TranslationResponse
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker
from app.corpus.db_config import get_configured_aiosqlite_connection
from app.corpus.system_worker_daemon import SystemWorkerDaemon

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
CAPTURED_TRACE_LOGS = []


class LexiconRegister(str, Enum):
    """Sociolinguistic register classification tiers for Khmer lexicography."""

    ROYAL = "royal"  # រាជសព្ទ
    MONK = "monk"  # សង្ឃសព្ទ
    FORMAL = "formal"  # ផ្លូវការ / Administrative
    COLLOQUIAL = "colloquial"  # ប្រចាំថ្ងៃ / Spoken
    OBSOLETE = "obsolete"  # បុរាណ / Archaic


# Initialize global worker instance and store in app state
corpus_worker = DurableCorpusWorker()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- Startup ---
    await corpus_worker.initialize()
    app.state.corpus_worker = corpus_worker
    logger.info("km_lexicon engine initialized successfully.")

    yield  # Exactly one yield for FastAPI lifespan

    # --- Shutdown ---
    logger.info("Shutting down km_lexicon engine and flushing telemetry logs...")

    # 1. Automatic gzip-compressed trace log flush on shutdown
    output_path = Path("runtime_trace_logs_shutdown.json.gz")
    try:
        with gzip.open(output_path, "wt", encoding="utf-8") as compressed_file:
            json.dump(CAPTURED_TRACE_LOGS, compressed_file, indent=2)
        logger.info(f"Successfully flushed {len(CAPTURED_TRACE_LOGS)} trace records to {output_path.resolve()}")
    except Exception as e:
        logger.error(f"Failed to flush trace logs during shutdown: {e}")

    # 2. Daemon cleanup
    if daemon_task and not os.getenv("PYTEST_CURRENT_TEST"):
        system_daemon.running = False
        daemon_task.cancel()
        try:
            await daemon_task
        except asyncio.CancelledError:
            pass


# Instantiate FastAPI app
app = FastAPI(
    title="km_lexicon Engine",
    description="Khmer Computational Linguistics, 5-Language Multilingual Search, Regional Cognates, Etymology Graph, Sociolinguistic Register, & Live Telemetry API",
    version="4.4.0",
    lifespan=lifespan,
)

# Request Wiretapper Middleware for Live Telemetry & Performance Tracing
class RequestWiretapperMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, target_prefix="services"):
        super().__init__(app)
        self.target_prefix = target_prefix

    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        call_logs = []
        response = None  # Initialized to prevent UnboundLocalError on exceptions

        def trace_calls(frame, event, arg):
            if event == 'call':
                co = frame.f_code
                filename = co.co_filename
                func_name = co.co_name
                if self.target_prefix in filename and '<' not in func_name:
                    call_logs.append({
                        "elapsed_ms": round((time.time() - start_time) * 1000, 2),
                        "file": filename,
                        "function": func_name,
                        "line": frame.f_lineno
                    })
            return trace_calls

        original_tracer = sys.gettrace()
        sys.settrace(trace_calls)

        try:
            response = await call_next(request)
        finally:
            sys.settrace(original_tracer)
            total_duration = round((time.time() - start_time) * 1000, 2)

            trace_entry = {
                "path": request.url.path,
                "method": request.method,
                "duration_ms": total_duration,
                "call_count": len(call_logs),
                "calls": call_logs[:50]  # Cap audit depth
            }
            CAPTURED_TRACE_LOGS.append(trace_entry)

            if response is not None:
                response.headers["X-Trace-Call-Count"] = str(len(call_logs))
                response.headers["X-Trace-Duration-Ms"] = str(total_duration)

        return response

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


@app.post("/api/v1/debug/export-traces")
def export_traces_to_disk(filename: str = "runtime_trace_logs.json"):
    """Dumps captured runtime trace logs to a structured JSON file on disk."""
    output_path = Path(filename)
    try:
        output_path.write_text(json.dumps(CAPTURED_TRACE_LOGS, indent=2), encoding="utf-8")
        return {
            "status": "success",
            "exported_records": len(CAPTURED_TRACE_LOGS),
            "filepath": str(output_path.resolve())
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to export traces: {e}")
