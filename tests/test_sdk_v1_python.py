from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from main import app
from sdks.python.km_lexicon_sdk import (
    AsyncKmLexiconClient,
    KmLexiconApiError,
    KmLexiconClient,
    KmLexiconRateLimitError,
)


def test_sync_sdk_parses_envelope_and_rate_limit_headers() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "X-RateLimit-Tier": "sandbox",
                "X-RateLimit-Limit": "60",
                "X-RateLimit-Remaining": "58",
                "X-RateLimit-Burst-Limit": "10",
                "X-RateLimit-Burst-Remaining": "9",
            },
            json={
                "outcome": "permitted",
                "reason": None,
                "data": {"query": "computer", "total": 1},
                "error": None,
            },
        )

    transport = httpx.MockTransport(handler)
    with KmLexiconClient("http://127.0.0.1:8000", transport=transport) as client:
        env = client.search("computer")
        assert env.outcome == "permitted"
        assert env.data == {"query": "computer", "total": 1}
        assert env.rate_limit.tier == "sandbox"
        assert env.rate_limit.limit == 60
        assert env.rate_limit.remaining == 58
        assert env.rate_limit.burst_limit == 10
        assert env.rate_limit.burst_remaining == 9


def test_sync_sdk_raises_rate_limit_error_on_429() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={
                "Retry-After": "4",
                "X-RateLimit-Tier": "sandbox",
                "X-RateLimit-Limit": "4",
                "X-RateLimit-Remaining": "0",
            },
            json={
                "outcome": "rate-limited",
                "reason": "rate_limit_exceeded",
                "data": None,
                "error": {
                    "code": "rate_limit_exceeded",
                    "message": "Too many requests",
                },
            },
        )

    transport = httpx.MockTransport(handler)
    with KmLexiconClient("http://127.0.0.1:8000", transport=transport) as client:
        with pytest.raises(KmLexiconRateLimitError) as exc_info:
            client.search("computer")
        assert exc_info.value.status_code == 429
        assert exc_info.value.retry_after == 4
        assert exc_info.value.envelope is not None
        assert exc_info.value.envelope.reason == "rate_limit_exceeded"


@pytest.mark.asyncio
async def test_async_sdk_against_fastapi_asgi_transport() -> None:
    transport = httpx.ASGITransport(app=app)
    with (
        patch("routers.search._typesense_collection_ready", return_value=False),
        patch("routers.search._query_typesense", return_value=[]),
    ):
        async with AsyncKmLexiconClient(
            "http://testserver", transport=transport
        ) as client:
            env = await client.search("computer")
            assert env.status_code == 200
            assert env.outcome in {"permitted", "degraded", "rate-limited", "refused"}
            assert env.rate_limit.tier in {None, "sandbox", "academic", "developer"}


def test_sync_sdk_raises_api_error_on_error_envelope() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={
                "outcome": "refused",
                "reason": "not_found",
                "data": None,
                "error": {"code": "not_found", "message": "Missing entry"},
            },
        )

    transport = httpx.MockTransport(handler)
    with KmLexiconClient("http://127.0.0.1:8000", transport=transport) as client:
        with pytest.raises(KmLexiconApiError) as exc_info:
            client.get_entry("nonexistent_xyz")
        assert exc_info.value.status_code == 404
        assert "Missing entry" in str(exc_info.value)
