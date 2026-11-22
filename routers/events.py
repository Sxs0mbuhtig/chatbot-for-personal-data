import logging
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/events", tags=["Events & Webhooks"])

# Global daemon references to prevent NameError
daemon_instance = None
daemon_task = None

class TriggerRequest(BaseModel):
    reason: str

@router.post("/trigger")
async def trigger_webhook(payload: TriggerRequest):
    """Webhook endpoint to wake up or trigger background daemon processing."""
    target = daemon_instance or daemon_task
    if not target:
        raise HTTPException(status_code=503, detail="daemon is not currently initialized")
    try:
        if hasattr(target, "trigger_wake"):
            await target.trigger_wake(reason=payload.reason)
        return {"status": "success", "message": f"Triggered successfully with reason: {payload.reason}"}
    except Exception as e:
        logger.error(f"Webhook trigger failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
