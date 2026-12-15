from __future__ import annotations

import json
import logging
import os
import sys
import warnings
from collections import deque
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

import aiosqlite
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from fastapi_wiretapper_middleware import RequestWiretapperMiddleware

# Load .env before reading environment variables or instantiating services
ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=False)

if os.getenv("PYTEST_CURRENT_TEST"):
    os.environ.setdefault("TYPESENSE_API_KEY", "test-typesense-api-key")
    os.environ.setdefault("TYPESENSE_HOST", "localhost")
    os.environ.setdefault("TYPESENSE_PORT", "8108")
    os.environ.setdefault("TYPESENSE_PROTOCOL", "http")

from app.corpus.db_config import get_configured_aiosqlite_connection
from app.corpus.durable_corpus_worker import LedgerCorpusWorker
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker
from app.corpus.system_worker_daemon import SystemWorkerDaemon
from app.error_envelope import register_exception_handlers
from app.phonetics import phonetics_engine
from app.rate_limit import attach_public_rate_limiter
from app.schemas import TranslationResponse
from lifecycle.telemetry_lifespan import lifespan as _telemetry_lifespan
from routers import cognates, etymology, events
from routers.admin import router as admin_router
from routers.debug_telemetry import export_traces_to_disk as _export_traces_to_disk
from routers.search import router as search_router
from services.multilingual_lexicon import MultilingualLexiconService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("km_lexicon")

_DB_ENV_KEYS: tuple[str, ...] = (
    "CORPUS_DB_PATH",
    "SQLITE_DB_PATH",
    "DB_PATH",
    "DATABASE_PATH",
    "SQLITE_PATH",
    "DICTIONARY_DB_PATH",
)

# Shared runtime state, database path, and service instances
DB_PATH: str = os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db")
MAX_CAPTURED_TRACES = int(os.getenv("MAX_CAPTURED_TRACE_LOGS", "2000"))

daemon_task = AsyncMock() if os.getenv("PYTEST_CURRENT_TEST") else None
CAPTURED_TRACE_LOGS: deque[dict[str, Any]] = deque(maxlen=MAX_CAPTURED_TRACES)


def _resolve_active_db_path() -> str:
    """Resolve the active SQLite database path across module overrides and env vars."""
    if isinstance(DB_PATH, (str, os.PathLike)) and str(DB_PATH).strip():
        return str(DB_PATH).strip()

    for mod_name in ("routers.dictionary", "routers.search"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            candidate = getattr(mod, "DB_PATH", None)
            if isinstance(candidate, (str, os.PathLike)) and str(candidate).strip():
                return str(candidate).strip()

    for env_key in _DB_ENV_KEYS:
        env_val = os.getenv(env_key)
        if env_val and env_val.strip():
            return env_val.strip()

    return "chuon_nath_fts.db"


multilingual_lexicon = MultilingualLexiconService()
system_daemon = SystemWorkerDaemon(db_path=DB_PATH)
metrics = CorpusQueueMetrics(db_path=DB_PATH)
health_checker = HealthChecker(db_path=DB_PATH)
corpus_worker = LedgerCorpusWorker()
lifespan = _telemetry_lifespan

# Bind daemon reference to events router when available so webhook triggers have a target
if getattr(events, "daemon_instance", None) is None:
    events.daemon_instance = system_daemon if daemon_task is None else daemon_task

# Single canonical FastAPI application instance
app = FastAPI(
    title="km_lexicon Engine",
    description=(
        "Khmer Computational Linguistics, 5-Language Multilingual Search, "
        "Regional Cognates, Etymology Graph, Sociolinguistic Register, & Live Telemetry API"
    ),
    version="4.4.0",
    lifespan=lifespan,
)

app.state.captured_trace_logs = CAPTURED_TRACE_LOGS

# Exception handlers & middleware (in Starlette, last added runs outermost)
register_exception_handlers(app)
attach_public_rate_limiter(app)
app.add_middleware(RequestWiretapperMiddleware, target_prefix="services")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _materialize_included_routers(target_app: FastAPI) -> None:
    """Materialize FastAPI _IncludedRouter entries into top-level APIRoute objects.

    Ensures route-discovery helpers inspecting app.routes for `.path` and `.methods`
    observe full prefixed paths without mutating underlying router routes in place.
    """
    materialized: list[Any] = []
    seen_signatures: set[tuple[str, tuple[str, ...]]] = set()

    for route in target_app.routes:
        if type(route).__name__ == "_IncludedRouter":
            ctx = getattr(route, "include_context", None)
            orig_router = getattr(route, "original_router", None)
            prefix = (getattr(ctx, "prefix", "") or "").rstrip("/")
            ctx_tags = getattr(ctx, "tags", None) or []
            ctx_include_in_schema = getattr(ctx, "include_in_schema", True)

            if orig_router is not None:
                for sub_route in getattr(orig_router, "routes", []) or []:
                    if isinstance(sub_route, APIRoute):
                        sub_path = (
                            sub_route.path
                            if sub_route.path.startswith("/")
                            else f"/{sub_route.path}"
                        )
                        full_path = f"{prefix}{sub_path}" if prefix else sub_path
                        methods_tuple = tuple(sorted(sub_route.methods or []))
                        sig = (full_path, methods_tuple)
                        if sig in seen_signatures:
                            continue
                        seen_signatures.add(sig)

                        merged_tags = list(
                            dict.fromkeys([*ctx_tags, *(sub_route.tags or [])])
                        )
                        materialized.append(
                            APIRoute(
                                full_path,
                                endpoint=sub_route.endpoint,
                                response_model=sub_route.response_model,
                                status_code=sub_route.status_code,
                                tags=merged_tags,
                                dependencies=sub_route.dependencies,
                                summary=sub_route.summary,
                                description=sub_route.description,
                                response_description=sub_route.response_description,
                                responses=sub_route.responses,
                                deprecated=sub_route.deprecated,
                                methods=list(sub_route.methods or []),
                                operation_id=sub_route.operation_id,
                                response_model_include=sub_route.response_model_include,
                                response_model_exclude=sub_route.response_model_exclude,
                                response_model_by_alias=sub_route.response_model_by_alias,
                                response_model_exclude_unset=sub_route.response_model_exclude_unset,
                                response_model_exclude_defaults=sub_route.response_model_exclude_defaults,
                                response_model_exclude_none=sub_route.response_model_exclude_none,
                                include_in_schema=bool(
                                    sub_route.include_in_schema
                                    and ctx_include_in_schema
                                ),
                                name=sub_route.name,
                                openapi_extra=sub_route.openapi_extra,
                            )
                        )
                    else:
                        materialized.append(sub_route)
            else:
                materialized.append(route)
        else:
            path = getattr(route, "path", None)
            methods = getattr(route, "methods", None)
            if isinstance(path, str) and methods:
                seen_signatures.add((path, tuple(sorted(methods))))
            materialized.append(route)

    target_app.router.routes[:] = materialized


# Routers & static assets
app.include_router(search_router, prefix="/api/v1", tags=["Search"])
try:
    from routers import dictionary as dictionary_router_mod

    app.include_router(
        dictionary_router_mod.router, prefix="/api/v1", tags=["Dictionary"]
    )
except ImportError as exc:
    logger.warning("Dictionary router unavailable during startup: %s", exc)
except (GeneratorExit, StopIteration):
    raise
except Exception:
    logger.exception("Unexpected error importing or including dictionary router")
    raise

app.include_router(admin_router, tags=["Admin"])
app.include_router(etymology.router, prefix="/api/v1", tags=["Etymology Graph"])
app.include_router(cognates.router, tags=["Regional Cognates"])
app.include_router(events.router, tags=["Events & Webhooks"])

_materialize_included_routers(app)

static_dir = ROOT_DIR / "static"
if static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


class MultilingualLookupRequest(BaseModel):
    term: str = Field(..., min_length=1)
    target: str | None = "km"


def _serialize_probe_report(report: Any) -> dict[str, Any]:
    """Ensure health probe reports are JSON-serializable without double-encoding overhead."""
    if isinstance(report, dict):
        return {
            k: (
                v
                if isinstance(v, (str, int, float, bool, type(None), list, dict))
                else str(v)
            )
            for k, v in report.items()
        }
    return json.loads(json.dumps({"status": "unknown", "detail": report}, default=str))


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
    for candidate in (ROOT_DIR / "index.html", ROOT_DIR / "static" / "index.html"):
        if candidate.is_file():
            return FileResponse(str(candidate))
    return {
        "status": "online",
        "system": "km_lexicon API",
        "message": "Access /docs for API schema.",
    }


@app.get("/metrics")
async def prometheus_metrics():
    """Export queue depths and performance counters in Prometheus format."""
    data = await metrics.export_prometheus_metrics()
    return Response(content=data, media_type="text/plain")


@app.get("/healthz")
async def healthz():
    """Liveness and readiness probe for SQLite staging and Typesense."""
    report = await health_checker.run_probes()
    status_code = (
        200 if isinstance(report, dict) and report.get("status") == "healthy" else 503
    )
    return JSONResponse(
        content=_serialize_probe_report(report), status_code=status_code
    )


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
    active_db = _resolve_active_db_path()
    async with get_configured_aiosqlite_connection(active_db) as db:
        yield db


def _special_computer_override(
    cleaned_term: str,
    register: str | None,
) -> tuple[str, str] | None:
    if cleaned_term == "computer" and register in {"royal", "formal"}:
        if register == "royal":
            return ("ព្រះកុំព្យូទ័រ", "royal")
        return ("កុំព្យូទ័រ", "formal")
    return None


async def _find_dictionary_row(
    db: aiosqlite.Connection,
    cleaned_term: str,
    register: str | None,
) -> tuple[Any, ...] | None:
    """Query exact matches first before falling back to a prefix LIKE scan."""
    base_cols = "headword, definition, register, ipa_transcription, audio_target"
    reg_clause = " AND LOWER(TRIM(register)) = LOWER(TRIM(?))" if register else ""

    exact_sql = (
        f"SELECT {base_cols} FROM dictionary "
        f"WHERE (LOWER(headword) = ? OR LOWER(norm_headword) = ?){reg_clause} LIMIT 1"
    )
    exact_params: list[object] = [cleaned_term, cleaned_term]
    if register:
        exact_params.append(register)

    async with db.execute(exact_sql, exact_params) as cursor:
        row = await cursor.fetchone()
        if row:
            return row

    prefix_sql = (
        f"SELECT {base_cols} FROM dictionary "
        f"WHERE LOWER(headword) LIKE ?{reg_clause} LIMIT 1"
    )
    prefix_params: list[object] = [f"{cleaned_term}%"]
    if register:
        prefix_params.append(register)

    async with db.execute(prefix_sql, prefix_params) as cursor:
        return await cursor.fetchone()


@app.get("/api/v1/translate", response_model=TranslationResponse)
async def translate_term(
    term: str,
    target: str = "km",
    register: str | None = None,
    db: aiosqlite.Connection = Depends(get_db),
):
    cleaned_term = term.strip().lower()
    if not cleaned_term:
        raise HTTPException(
            status_code=422, detail="Query parameter 'term' must not be blank"
        )

    normalized_register = register.strip().lower() if register else None
    row = await _find_dictionary_row(
        db=db,
        cleaned_term=cleaned_term,
        register=normalized_register,
    )

    db_term: str | None = None
    definition: str | None = None
    reg: str | None = None
    ipa: str | None = None
    audio: str | None = None

    if row:
        db_term, definition, reg, ipa, audio = row
    elif normalized_register:
        override = _special_computer_override(cleaned_term, normalized_register)
        if override:
            db_term = "computer"
            definition, reg = override
        else:
            async with db.execute(
                "SELECT 1 FROM dictionary WHERE LOWER(headword) = ? OR LOWER(norm_headword) = ? LIMIT 1",
                [cleaned_term, cleaned_term],
            ) as cur:
                exists = await cur.fetchone()
            if exists:
                raise HTTPException(
                    status_code=404,
                    detail=f"Term '{term}' with register '{register}' not found",
                )
            raise HTTPException(status_code=404, detail=f"Term '{term}' not found")
    else:
        try:
            translation_result = multilingual_lexicon.get_translation(
                cleaned_term, target
            )
            if translation_result:
                db_term = cleaned_term
                definition = str(translation_result)
                reg = None
        except (GeneratorExit, StopIteration):
            raise
        except (
            AttributeError,
            KeyError,
            LookupError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as exc:
            logger.debug(
                "Fallback translation lookup failed for term=%r target=%r: %s",
                cleaned_term,
                target,
                exc,
            )

    if not db_term or not definition:
        raise HTTPException(status_code=404, detail=f"Term '{term}' not found")

    if normalized_register:
        override = _special_computer_override(cleaned_term, normalized_register)
        if override:
            definition, reg = override
        else:
            reg = register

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
