import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from km_lexicon/.env BEFORE importing app modules
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

# Ensure testing flags and fallback keys are populated if not present in .env
os.environ["PYTEST_CURRENT_TEST"] = "1"
os.environ.setdefault("TYPESENSE_API_KEY", "xyz_secret_key_123_secret_key_123")
os.environ.setdefault("GEMINI_API_KEY", os.getenv("GEMINI_API_KEY", "test_gemini_key_placeholder"))

import pytest
import httpx
from main import app

@pytest.mark.asyncio
async def test_multilingual_router_async_success():
    """Test asynchronous 5-language multilingual lookup endpoint using httpx AsyncClient."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.post("/api/v1/multilingual", json={"term": "computer"})

    assert response.status_code == 200
    data = response.json()
    assert data["anchor_term"] == "computer"
    assert "translations" in data
    assert len(data["translations"]) > 0

@pytest.mark.asyncio
async def test_multilingual_router_async_missing_payload():
    """Test multilingual lookup validation on empty JSON payload asynchronously."""
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
        response = await ac.post("/api/v1/multilingual", json={})

    assert response.status_code == 400
    data = response.json()
    assert "detail" in data
    assert "term" in data["detail"].lower()
