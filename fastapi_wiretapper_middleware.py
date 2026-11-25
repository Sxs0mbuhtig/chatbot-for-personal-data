# fastapi_wiretapper_middleware.py
import time
import sys
from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

class RequestWiretapperMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, target_prefix="services"):
        super().__init__(app)
        self.target_prefix = target_prefix

    async def dispatch(self, request: Request, call_next):
        start_time = time.time()
        call_logs = []

        def _request_trace_calls(frame, event, arg):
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
            return _request_trace_calls

        # Activate trace for the duration of the request lifecycle
        original_tracer = sys.gettrace()
        sys.settrace(_request_trace_calls)

        response = None

        try:
            response = await call_next(request)
        finally:
            sys.settrace(original_tracer)
            total_duration = round((time.time() - start_time) * 1000, 2)
            # Attach telemetry or log the captured cross-module call sequence
            response.headers["X-Trace-Call-Count"] = str(len(call_logs))
            response.headers["X-Trace-Duration-Ms"] = str(total_duration)

        return response
