from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, List, Optional

from fastapi import FastAPI

logger = logging.getLogger("km_lexicon.telemetry_lifespan")

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SHUTDOWN_LOG_PATH = ROOT_DIR / "logs" / "runtime_trace_logs_shutdown.json"

# Fallback buffer when no shared/app-state trace buffer is provided
CAPTURED_TRACE_LOGS: List[dict[str, Any]] = []


def _resolve_trace_buffer(app: FastAPI) -> List[dict[str, Any]]:
    """Prefer app.state / main trace buffer if present so live wiretapper logs aren't missed."""
    state_logs = getattr(app.state, "captured_trace_logs", None)
    if isinstance(state_logs, list):
        return state_logs

    main_mod = globals().get("main")
    if main_mod is None:
        import sys
        main_mod = sys.modules.get("main")

    if main_mod is not None and isinstance(getattr(main_mod, "CAPTURED_TRACE_LOGS", None), list):
        return main_mod.CAPTURED_TRACE_LOGS

    return CAPTURED_TRACE_LOGS


def _resolve_output_path(custom_path: Optional[Path] = None) -> Path:
    if custom_path is not None:
        return custom_path
    env_path = (os.getenv("TELEMETRY_SHUTDOWN_LOG_PATH") or "").strip()
    if env_path:
        path = Path(env_path)
        return path if path.is_absolute() else (ROOT_DIR / path)
    return DEFAULT_SHUTDOWN_LOG_PATH


def _write_json_atomic(target_path: Path, payload: List[dict[str, Any]]) -> Path:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False, default=str)

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return target_path


async def flush_trace_logs(
    records: List[dict[str, Any]],
    output_path: Optional[Path] = None,
) -> Path:
    """Asynchronously persist captured runtime trace logs to disk atomically."""
    resolved_path = _resolve_output_path(output_path)
    snapshot = list(records)
    return await asyncio.to_thread(_write_json_atomic, resolved_path, snapshot)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup initialization and graceful shutdown trace log flushing."""
    logger.info("FastAPI application starting up. Initializing telemetry monitors...")
    trace_buffer = _resolve_trace_buffer(app)
    app.state.captured_trace_logs = trace_buffer
    try:
        yield
    finally:
        logger.info("FastAPI application shutting down. Flushing runtime trace logs to disk...")
        try:
            written_path = await flush_trace_logs(trace_buffer)
            logger.info(
                "Successfully flushed %d trace records to %s",
                len(trace_buffer),
                written_path.resolve(),
            )
        except Exception as exc:
            logger.error("Failed to flush trace logs during shutdown: %s", exc, exc_info=True)


# Standalone FastAPI instance for direct lifecycle/telemetry checks
app = FastAPI(lifespan=lifespan)
