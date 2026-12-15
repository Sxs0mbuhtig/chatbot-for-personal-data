from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

logger = logging.getLogger("km_lexicon.debug_telemetry")

router = APIRouter(prefix="/api/v1/debug", tags=["Telemetry"])

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_EXPORT_DIR = ROOT_DIR / "logs" / "telemetry"

# Fallback container when no app.state or main trace buffer is active
CAPTURED_TRACE_LOGS: list[dict[str, Any]] = []

_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.json$")


def _resolve_trace_buffer(request: Request | None = None) -> list[dict[str, Any]]:
    """Resolve the active trace buffer across app.state, lifecycle/main modules, or fallback."""
    if request is not None:
        state_logs = getattr(request.app.state, "captured_trace_logs", None)
        if isinstance(state_logs, list):
            return state_logs

    for mod_name in ("lifecycle.telemetry_lifespan", "main"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            if mod_name == "main" and hasattr(mod, "app"):
                state_logs = getattr(mod.app.state, "captured_trace_logs", None)
                if isinstance(state_logs, list):
                    return state_logs

            mod_logs = getattr(mod, "CAPTURED_TRACE_LOGS", None)
            if isinstance(mod_logs, list) and mod_logs is not CAPTURED_TRACE_LOGS:
                return mod_logs

    return CAPTURED_TRACE_LOGS


def _resolve_export_dir() -> Path:
    """Resolve the target directory for exported telemetry JSON files."""
    env_dir = (os.getenv("TELEMETRY_EXPORT_DIR") or "").strip()
    if not env_dir:
        return DEFAULT_EXPORT_DIR
    candidate = Path(env_dir)
    return candidate if candidate.is_absolute() else (ROOT_DIR / candidate)


def _sanitize_export_filename(filename: str) -> str:
    """Prevent path traversal by forcing a safe basename under the telemetry export directory."""
    cleaned = Path(filename).name.strip()
    if not cleaned:
        cleaned = "runtime_trace_logs.json"
    if not cleaned.lower().endswith(".json"):
        cleaned = f"{cleaned}.json"
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", cleaned)
    if not _SAFE_FILENAME_RE.match(cleaned) or cleaned in {".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid export filename")
    return cleaned


def _write_traces_atomic(target_path: Path, records: list[dict[str, Any]]) -> Path:
    """Atomically write trace records to disk using a temporary file and fsync + replace."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(records, indent=2, ensure_ascii=False, default=str)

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
    except (OSError, TypeError, ValueError):
        if tmp_path.exists():
            with suppress(OSError):
                tmp_path.unlink()
        raise
    return target_path


async def export_traces_to_disk(
    filename: str = "runtime_trace_logs.json",
    request: Request | None = None,
) -> dict[str, Any]:
    """Atomically dump captured runtime trace logs to a JSON file inside the telemetry directory."""
    safe_name = _sanitize_export_filename(filename)
    export_dir = _resolve_export_dir().resolve()
    output_path = (export_dir / safe_name).resolve()

    if export_dir not in output_path.parents:
        raise HTTPException(
            status_code=400, detail="Export path escapes telemetry directory"
        )

    records = list(_resolve_trace_buffer(request))
    try:
        written = await asyncio.to_thread(_write_traces_atomic, output_path, records)
        return {
            "status": "success",
            "exported_records": len(records),
            "filepath": str(written),
        }
    except HTTPException:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        logger.exception("Failed to export traces to %s", output_path)
        raise HTTPException(
            status_code=500, detail=f"Failed to export traces: {exc}"
        ) from exc


@router.post("/export-traces")
async def post_export_traces(
    request: Request,
    filename: str = "runtime_trace_logs.json",
) -> dict[str, Any]:
    """HTTP endpoint to dump captured runtime trace logs to disk."""
    return await export_traces_to_disk(filename=filename, request=request)


@router.get("/traces")
async def list_traces(
    request: Request,
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict[str, Any]:
    """Return recent captured trace records without mutating or writing to disk."""
    records = _resolve_trace_buffer(request)
    effective_limit = max(1, min(limit, 1000))
    sliced = records[-effective_limit:]
    return {
        "status": "ok",
        "total_records": len(records),
        "returned_records": len(sliced),
        "traces": sliced,
    }


@router.delete("/traces")
async def clear_traces(request: Request) -> dict[str, Any]:
    """Clear in-memory captured trace records."""
    records = _resolve_trace_buffer(request)
    count = len(records)
    records.clear()
    return {
        "status": "cleared",
        "cleared_records": count,
    }
