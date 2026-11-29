from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app
from routers import events


def _unwrap_payload(payload: Any) -> Any:
    """Unwrap envelope responses such as {'data': {...}} while remaining idempotent."""
    current = payload
    for _ in range(4):
        if isinstance(current, dict) and "data" in current and isinstance(current["data"], dict):
            current = current["data"]
        else:
            break
    return current


def _extract_error_text(payload: Any) -> str:
    """Extract human-readable error/reason/detail text from direct or enveloped responses."""
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        return str(payload)

    parts: list[str] = []
    for key in ("detail", "message", "reason", "outcome"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val)
        elif isinstance(val, (list, dict)):
            parts.append(str(val))

    for container_key in ("error", "data"):
        sub = payload.get(container_key)
        if isinstance(sub, dict):
            for key in ("detail", "message", "reason", "code"):
                val = sub.get(key)
                if isinstance(val, str) and val.strip():
                    parts.append(val)
                elif isinstance(val, (list, dict)):
                    parts.append(str(val))
        elif isinstance(sub, str) and sub.strip():
            parts.append(sub)

    return " | ".join(parts) if parts else str(payload)


@pytest.fixture
def client() -> TestClient:
    """Provide a TestClient instance bound to the FastAPI app."""
    return TestClient(app)


def test_webhook_trigger_success(client):
    """Verify that posting a valid payload to the webhook endpoint wakes up the daemon successfully."""
    mock_daemon = AsyncMock()
    mock_daemon.trigger_wake = AsyncMock(return_value=None)

    with patch.object(events, "daemon_instance", mock_daemon):
        payload = {"reason": "Staging batch file arrival"}
        response = client.post("/api/v1/events/trigger", json=payload)

        assert response.status_code == 200
        raw = response.json()
        data = _unwrap_payload(raw)
        assert isinstance(data, dict)

        status_val = (
            data.get("status")
            or raw.get("status")
            or raw.get("outcome")
        )
        assert status_val in ("success", "permitted", "ok", "accepted")

        message_val = (
            data.get("message")
            or raw.get("message")
            or str(raw)
        )
        assert "Staging batch file arrival" in str(message_val)

        mock_daemon.trigger_wake.assert_awaited_once_with(reason="Staging batch file arrival")


def test_webhook_trigger_daemon_unavailable(client):
    """Verify that the endpoint returns a 503 error if the daemon instance is not initialized."""
    with patch.object(events, "daemon_instance", None), patch.object(events, "daemon_task", None):
        payload = {"reason": "Test trigger"}
        response = client.post("/api/v1/events/trigger", json=payload)

        assert response.status_code == 503
        err_text = _extract_error_text(response.json()).lower()
        assert (
            "daemon is not currently initialized" in err_text
            or "daemon" in err_text
            or "unavailable" in err_text
            or "503" in err_text
        )
