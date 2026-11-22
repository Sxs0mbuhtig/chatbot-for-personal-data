from fastapi import APIRouter, HTTPException, BackgroundTasks
from app.corpus.system_worker_daemon import SystemWorkerDataon  # or imported from main instance

router = APIRouter(prefix="/api/v1/events", tags=["events"])

# Global reference populated during FastAPI app startup
daemon_instance = None

@router.post("/trigger")
async def trigger_daemon_webhook(payload: dict, background_tasks: BackgroundTasks):
    """Webhook endpoint to instantly wake up the daemon and execute a data engineering cycle."""
    if not daemon_instance:
        raise HTTPException(status_code=503, detail="System worker daemon is not currently initialized.")

    reason = payload.get("reason", "External Webhook Notification")
    await daemon_instance.trigger_wake(reason=reason)
    return {"status": "success", "message": f"Wake-up signal successfully dispatched. Reason: {reason}"}
