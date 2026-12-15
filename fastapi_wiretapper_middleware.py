from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

logger = logging.getLogger("km_lexicon.wiretapper")


def _matches_target_prefix(filepath: str, target_prefix: str) -> bool:
    """Match target_prefix against normalized path segments rather than loose substrings."""
    if not filepath or not target_prefix:
        return False
    normalized = filepath.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p]
    target_parts = [p for p in target_prefix.replace("\\", "/").split("/") if p]
    if not target_parts or len(target_parts) > len(parts):
        return False
    for idx in range(len(parts) - len(target_parts) + 1):
        if parts[idx : idx + len(target_parts)] == target_parts:
            return True
    return False


def _resolve_trace_sink(request: Request) -> list[dict[str, Any]] | None:
    """Locate the shared trace log list on app.state or telemetry modules if available."""
    state_logs = getattr(
        getattr(request.app, "state", None), "captured_trace_logs", None
    )
    if isinstance(state_logs, list):
        return state_logs

    for mod_name in ("lifecycle.telemetry_lifespan", "routers.debug_telemetry", "main"):
        mod = sys.modules.get(mod_name)
        if mod is not None:
            mod_logs = getattr(mod, "CAPTURED_TRACE_LOGS", None)
            if isinstance(mod_logs, list):
                return mod_logs
    return None


class RequestWiretapperMiddleware(BaseHTTPMiddleware):
    """Captures lightweight call telemetry for matching modules and attaches trace headers."""

    def __init__(
        self,
        app: ASGIApp,
        target_prefix: str = "services",
        max_calls_per_request: int = 500,
        max_stored_traces: int = 2000,
        record_to_buffer: bool = True,
        attach_headers: bool = True,
    ) -> None:
        super().__init__(app)
        self.target_prefix = target_prefix
        self.max_calls_per_request = max(1, max_calls_per_request)
        self.max_stored_traces = max(1, max_stored_traces)
        self.record_to_buffer = record_to_buffer
        self.attach_headers = attach_headers

    async def dispatch(self, request: Request, call_next):
        start_perf = time.perf_counter()
        call_logs: list[dict[str, Any]] = []
        truncated = False
        status_code: int | None = None
        error_type: str | None = None

        def _request_trace_calls(frame, event, arg):
            nonlocal truncated
            if event == "call":
                if len(call_logs) >= self.max_calls_per_request:
                    truncated = True
                    return _request_trace_calls
                co = frame.f_code
                filename = co.co_filename
                func_name = co.co_name
                if "<" not in func_name and _matches_target_prefix(
                    filename, self.target_prefix
                ):
                    call_logs.append(
                        {
                            "elapsed_ms": round(
                                (time.perf_counter() - start_perf) * 1000, 2
                            ),
                            "file": Path(filename).name,
                            "path": filename,
                            "function": func_name,
                            "line": frame.f_lineno,
                        }
                    )
            return _request_trace_calls

        original_tracer = sys.gettrace()
        sys.settrace(_request_trace_calls)

        response = None
        try:
            response = await call_next(request)
            status_code = getattr(response, "status_code", None)
            return response
        except Exception as exc:
            error_type = type(exc).__name__
            raise
        finally:
            try:
                sys.settrace(original_tracer)
            except (RuntimeError, TypeError, ValueError) as trace_err:
                logger.debug(
                    "Failed restoring previous sys.settrace hook: %s", trace_err
                )

            total_duration_ms = round((time.perf_counter() - start_perf) * 1000, 2)

            if self.record_to_buffer:
                sink = _resolve_trace_sink(request)
                if sink is not None:
                    trace_entry: dict[str, Any] = {
                        "method": request.method,
                        "path": request.url.path,
                        "status_code": status_code,
                        "error": error_type,
                        "duration_ms": total_duration_ms,
                        "call_count": len(call_logs),
                        "truncated": truncated,
                        "target_prefix": self.target_prefix,
                        "calls": call_logs,
                    }
                    sink.append(trace_entry)
                    if len(sink) > self.max_stored_traces:
                        del sink[: len(sink) - self.max_stored_traces]

            if (
                self.attach_headers
                and response is not None
                and hasattr(response, "headers")
            ):
                response.headers["X-Trace-Call-Count"] = str(len(call_logs))
                response.headers["X-Trace-Duration-Ms"] = str(total_duration_ms)
