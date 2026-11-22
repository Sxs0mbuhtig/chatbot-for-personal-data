# main.py or lifecycle/telemetry_lifespan.py
import json
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI

# In-memory container for captured trace logs
CAPTURED_TRACE_LOGS = []

@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- Startup Phase ---
    print("FastAPI application starting up. Initializing telemetry monitors...")
    yield
    # --- Shutdown Phase ---
    print("FastAPI application shutting down. Flushing runtime trace logs to disk...")
    output_path = Path("runtime_trace_logs_shutdown.json")
    try:
        output_path.write_text(json.dumps(CAPTURED_TRACE_LOGS, indent=2), encoding="utf-8")
        print(f"Successfully flushed {len(CAPTURED_TRACE_LOGS)} trace records to {output_path.resolve()}")
    except Exception as e:
        print(f"Failed to flush trace logs during shutdown: {e}")

# Wire lifespan into your FastAPI application instance
app = FastAPI(lifespan=lifespan)
