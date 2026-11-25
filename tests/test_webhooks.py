import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock, patch
from main import app
from routers import events

#@pytest.fixture
#def client():
    #"""Provides a fresh TestClient instance for FastAPI routing tests."""
    #with TestClient(app) as c:
        #yield c

def test_webhook_trigger_success(client):
    """Verify that posting a valid payload to the webhook endpoint wakes up the daemon successfully."""
    mock_daemon = AsyncMock()
    mock_daemon.trigger_wake = AsyncMock(return_value=None)

    with patch.object(events, "daemon_instance", mock_daemon):
        payload = {"reason": "Staging batch file arrival"}
        response = client.post("/api/v1/events/trigger", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "Staging batch file arrival" in data["message"]

        mock_daemon.trigger_wake.assert_awaited_once_with(reason="Staging batch file arrival")

def test_webhook_trigger_daemon_unavailable(client):
    """Verify that the endpoint returns a 503 error if the daemon instance is not initialized."""
    with patch.object(events, "daemon_instance", None), patch.object(events, "daemon_task", None):
        payload = {"reason": "Test trigger"}
        response = client.post("/api/v1/events/trigger", json=payload)

        assert response.status_code == 503
        assert "daemon is not currently initialized" in response.json()["detail"]
