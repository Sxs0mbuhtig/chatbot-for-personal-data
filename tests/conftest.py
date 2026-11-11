import os
import warnings
from pathlib import Path
from dotenv import load_dotenv

# Explicitly load .env from the root directory BEFORE any app modules import
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

# Ignore upstream Typesense / typing_extensions deprecation warnings under -W error
warnings.filterwarnings(
    "ignore",
    category=DeprecationWarning,
    module=r"(typesense|typing_extensions)",
)

import asyncio
import pytest
import httpx
from main import app

@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the session."""
    policy = asyncio.get_event_loop_policy()
    loop = policy.new_event_loop()
    asyncio.set_event_loop(loop)
    yield loop
    loop.close()


@pytest.fixture(scope="session")
async def async_client():
    """Session-scoped async HTTP client for FastAPI tests."""
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
