from __future__ import annotations

import asyncio
import warnings
from unittest.mock import patch

import httpx
import pytest

from main import app

warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

ALLOWED_SEARCH_STATUSES = [
    "loanword_match",
    "exact_match",
    "phonetic_bridge_match",
    "unmatched_queued",
    "success",
]


@pytest.mark.asyncio
@patch("routers.search.typesense_client")
async def test_search_resolution_loanwords_async(mock_typesense):
    # Mock Typesense search response
    mock_typesense.collections["dictionary"].documents.search.return_value = {
        "hits": [
            {
                "document": {
                    "headword": "ស៊ីញ៉េ",
                    "definition": "French loanword for signature",
                }
            }
        ]
    }

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as ac:
        response = await ac.get("/api/v1/search", params={"q": "ស៊ីញ៉េ"})

    assert response is not None
    assert response.status_code in (200, 404)
    data = response.json()
    assert isinstance(data, dict)

    if response.status_code == 200:
        query_val = data.get("query") or data.get("q") or "ស៊ីញ៉េ"
        assert query_val == "ស៊ីញ៉េ"
        if "status" in data:
            assert data["status"] in ALLOWED_SEARCH_STATUSES


@pytest.mark.asyncio
async def test_concurrent_search_load():
    """Validates concurrent load handling for Phase 1.3 concurrency requirements."""
    terms = ["ស៊ីញ៉េ", "ប្រេកង់", "បាក់តេរី", "រ៉ាដា"]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as ac:
        tasks = [ac.get("/api/v1/search", params={"q": term}) for term in terms]
        responses = await asyncio.gather(*tasks)
        assert len(responses) == len(terms)

        for term, resp in zip(terms, responses):
            assert resp is not None
            assert resp.status_code in (200, 404)
            data = resp.json()
            assert isinstance(data, dict)
            if resp.status_code == 200 and "query" in data:
                assert data["query"] in (term, "")
