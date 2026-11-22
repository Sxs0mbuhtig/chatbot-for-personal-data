# routers/debug_telemetry.py
import json
from pathlib import Path
from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/v1/debug", tags=["Telemetry"])

# Global or app-state container for captured trace logs
CAPTURED_TRACE_LOGS = []

@router.post("/export-traces")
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
