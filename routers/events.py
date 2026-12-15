from __future__ import annotations

import inspect
import logging
from typing import Any

from fastapi import APIRouter, status
from pydantic import BaseModel, ConfigDict, Field

from app.error_envelope import (
    GuardRefusedError,
    GuardRefusedReason,
    QueryOutcome,
    QueryResponseEnvelope,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/events", tags=["Events & Webhooks"])

# Global daemon references to prevent NameError
daemon_instance: Any | None = None
daemon_task: Any | None = None


class TriggerRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    reason: str = Field(
        ..., min_length=1, description="Reason for waking or triggering the daemon"
    )


class WebhookTriggerResult(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    status: str
    reason: str
    message: str


class WebhookTriggerEnvelope(QueryResponseEnvelope[WebhookTriggerResult]):
    """Concrete OpenAPI 3.1 envelope binding WebhookTriggerResult as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for webhook daemon trigger requests",
    )
    data: WebhookTriggerResult | None = Field(
        default=None,
        description="Trigger execution summary when outcome is 'permitted'",
    )


@router.post(
    "/trigger",
    response_model=WebhookTriggerEnvelope,
    responses={
        422: {
            "model": QueryResponseEnvelope,
            "description": "Invalid trigger request payload",
        },
        500: {
            "model": QueryResponseEnvelope,
            "description": "Webhook trigger execution error",
        },
        503: {
            "model": QueryResponseEnvelope,
            "description": "Background daemon unavailable",
        },
    },
)
async def trigger_webhook(payload: TriggerRequest) -> WebhookTriggerEnvelope:
    """Webhook endpoint to wake up or trigger background daemon processing."""
    cleaned_reason = payload.reason.strip()
    if not cleaned_reason:
        raise GuardRefusedError(
            message="Trigger 'reason' must not be empty or whitespace",
            reason=GuardRefusedReason.POLICY_BLOCKED,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    target = daemon_instance or daemon_task
    if not target:
        raise GuardRefusedError(
            message="daemon is not currently initialized",
            reason=GuardRefusedReason.FORBIDDEN_OPERATION,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    try:
        if hasattr(target, "trigger_wake"):
            wake_res = target.trigger_wake(reason=cleaned_reason)
            if inspect.isawaitable(wake_res):
                await wake_res

        result_payload = WebhookTriggerResult(
            status="success",
            reason=cleaned_reason,
            message=f"Triggered successfully with reason: {cleaned_reason}",
        )
        return WebhookTriggerEnvelope(
            outcome=QueryOutcome.PERMITTED,
            reason=None,
            data=result_payload,
            error=None,
        )
    except GuardRefusedError:
        raise
    except Exception as e:
        logger.error(f"Webhook trigger failed: {e}")
        raise RuntimeError(str(e)) from e
