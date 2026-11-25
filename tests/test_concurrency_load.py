from __future__ import annotations

import asyncio
import warnings

import httpx
import pytest

from main import app

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)


@pytest.mark.asyncio
async def test_high_concurrency_search_load():
    """Simulates high-concurrency search request bursts (60+ simultaneous requests) against FastAPI endpoint."""
    queries = [
        "កម្ពុជា",
        "កង",
        "សេចក្តី",
        "វចនានុក្រម",
        "អក្សរ",
        "បារាំង",
        "ហ្វ្លូ",
        "ស៊ីញ៉េ",
        "តេងតាងៗ",
        "ពាក្យមិនស្គាល់៩៩",
    ]

    # Use ASGITransport for high-performance in-memory async testing with httpx
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as ac:
        tasks = [
            ac.get("/api/v1/search", params={"q": queries[i % len(queries)]})
            for i in range(60)
        ]

        # Execute all requests concurrently
        responses = await asyncio.gather(*tasks)
        assert len(responses) == 60

        # Validate response integrity across all concurrent workers
        for idx, resp in enumerate(responses):
            expected_query = queries[idx % len(queries)]
            assert resp is not None
            assert resp.status_code in (200, 404)

            if resp.status_code == 404:
                detail = resp.json()
                assert isinstance(detail, dict)
                continue

            data = resp.json()
            assert isinstance(data, dict)
            if "query" in data:
                assert data["query"] in (expected_query, "")
            if "status" in data:
                assert isinstance(data["status"], str)
            if "results" in data:
                assert isinstance(data["results"], (list, dict))
            elif "hits" in data:
                assert isinstance(data["hits"], (list, dict))
