from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.rate_limit import (
    ClientTier,
    PublicRateLimitMiddleware,
    TierPolicy,
    attach_public_rate_limit_middleware,
    attach_public_rate_limiter,
)
from app.schemas import QueryOutcome, RateLimitedReason


class FakeClock:
    """Deterministic monotonic clock for sliding-window rate-limit tests."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


@pytest.fixture(autouse=True)
def _enforce_rate_limit_in_module(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Ensure rate-limit enforcement is active during rate-limiter unit/integration tests."""
    monkeypatch.setenv("KM_TEST_ENFORCE_RATE_LIMIT", "1")
    yield


@pytest.fixture
def clock() -> FakeClock:
    """Provide a fresh deterministic clock per test."""
    return FakeClock(start=1000.0)


def _default_policies() -> dict[ClientTier, TierPolicy]:
    return {
        ClientTier.SANDBOX: TierPolicy(
            burst_limit=2,
            burst_window_seconds=5.0,
            sustained_limit=4,
            sustained_window_seconds=60.0,
        ),
        ClientTier.ACADEMIC: TierPolicy(
            burst_limit=3,
            burst_window_seconds=5.0,
            sustained_limit=6,
            sustained_window_seconds=60.0,
        ),
        ClientTier.DEVELOPER: TierPolicy(
            burst_limit=5,
            burst_window_seconds=5.0,
            sustained_limit=10,
            sustained_window_seconds=60.0,
        ),
    }


def _build_test_app(
    *,
    clock: FakeClock,
    policies: dict[ClientTier, TierPolicy] | None = None,
    allow_tier_header_override: bool = False,
    trusted_proxies: tuple[str, ...] = ("127.0.0.1", "::1", "192.168.200.1"),
) -> FastAPI:
    app = FastAPI()

    @app.get("/api/v1/query")
    async def public_query() -> dict[str, str]:
        return {"status": "ok"}

    @app.options("/api/v1/query")
    async def public_query_options() -> dict[str, str]:
        return {"status": "options"}

    # Bypass / internal routes
    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "healthy"}

    @app.get("/docs")
    async def docs() -> dict[str, str]:
        return {"status": "docs"}

    @app.get("/api/v1/admin/curate-telemetry")
    async def curate_telemetry() -> dict[str, str]:
        return {"status": "telemetry"}

    @app.post("/api/v1/events/trigger")
    async def events_trigger() -> dict[str, str]:
        return {"status": "triggered"}

    @app.post("/api/v1/batch/run")
    async def batch_run() -> dict[str, str]:
        return {"status": "batch"}

    @app.post("/curate/next")
    async def curate_next() -> dict[str, str]:
        return {"status": "curating"}

    @app.get("/internal/metrics")
    async def internal_metrics() -> dict[str, str]:
        return {"status": "internal"}

    @app.post("/ollama/generate")
    async def ollama_generate() -> dict[str, str]:
        return {"status": "ollama"}

    @app.post("/embeddings/encode")
    async def embeddings_encode() -> dict[str, str]:
        return {"status": "embeddings"}

    attach_public_rate_limiter(
        app,
        enabled=True,
        policies=policies or _default_policies(),
        trusted_proxies=trusted_proxies,
        clock=clock,
        allow_tier_header_override=allow_tier_header_override,
    )
    return app


def test_sandbox_hits_429_while_developer_and_academic_continue_succeeding(
    clock: FakeClock,
) -> None:
    clock.now = 700.0
    app = _build_test_app(
        clock=clock,
        policies={
            ClientTier.SANDBOX: TierPolicy(
                burst_limit=1,
                burst_window_seconds=10.0,
                sustained_limit=2,
                sustained_window_seconds=60.0,
            ),
            ClientTier.ACADEMIC: TierPolicy(
                burst_limit=2,
                burst_window_seconds=10.0,
                sustained_limit=5,
                sustained_window_seconds=60.0,
            ),
            ClientTier.DEVELOPER: TierPolicy(
                burst_limit=4,
                burst_window_seconds=10.0,
                sustained_limit=10,
                sustained_window_seconds=60.0,
            ),
        },
    )

    with TestClient(app, client=("198.51.100.77", 50000)) as client:
        assert client.get("/api/v1/query").status_code == 200
        sandbox_429 = client.get("/api/v1/query")
        assert sandbox_429.status_code == 429
        assert int(sandbox_429.headers["Retry-After"]) >= 1
        assert sandbox_429.headers["X-RateLimit-Tier"] == "sandbox"

        acad_ok = client.get("/api/v1/query", headers={"X-API-Key": "acad_test_key"})
        assert acad_ok.status_code == 200
        assert acad_ok.headers["X-RateLimit-Tier"] == "academic"

        dev_ok = client.get("/api/v1/query", headers={"X-API-Key": "dev_test_key"})
        assert dev_ok.status_code == 200
        assert dev_ok.headers["X-RateLimit-Tier"] == "developer"


def test_tier_policy_validation_rejects_non_positive_values() -> None:
    with pytest.raises(ValueError, match="burst_limit"):
        TierPolicy(burst_limit=0, burst_window_seconds=5.0, sustained_limit=10)
    with pytest.raises(ValueError, match="sustained_limit"):
        TierPolicy(burst_limit=2, burst_window_seconds=5.0, sustained_limit=0)
    with pytest.raises(ValueError, match="burst_window_seconds"):
        TierPolicy(burst_limit=2, burst_window_seconds=0.0, sustained_limit=10)
    with pytest.raises(ValueError, match="sustained_window_seconds"):
        TierPolicy(
            burst_limit=2,
            burst_window_seconds=5.0,
            sustained_limit=10,
            sustained_window_seconds=-1.0,
        )


def test_attach_alias_and_middleware_class_available() -> None:
    assert attach_public_rate_limit_middleware is attach_public_rate_limiter
    assert PublicRateLimitMiddleware is not None


def test_burst_limit_vs_sustained_limit_triggers_and_recovery(clock: FakeClock) -> None:
    clock.now = 100.0
    app = _build_test_app(clock=clock)

    with TestClient(app, client=("198.51.100.10", 50000)) as client:
        r1 = client.get("/api/v1/query")
        assert r1.status_code == 200
        assert r1.headers["X-RateLimit-Tier"] == "sandbox"
        assert r1.headers["X-RateLimit-Limit"] == "4"
        assert r1.headers["X-RateLimit-Remaining"] == "3"
        assert r1.headers["X-RateLimit-Burst-Limit"] == "2"
        assert r1.headers["X-RateLimit-Burst-Remaining"] == "1"

        clock.advance(1.0)
        r2 = client.get("/api/v1/query")
        assert r2.status_code == 200
        assert r2.headers["X-RateLimit-Remaining"] == "2"
        assert r2.headers["X-RateLimit-Burst-Remaining"] == "0"

        clock.advance(1.0)
        r3 = client.get("/api/v1/query")
        assert r3.status_code == 429
        assert int(r3.headers["Retry-After"]) >= 1
        assert r3.headers["X-RateLimit-Remaining"] == "0"
        assert r3.headers["X-RateLimit-Burst-Remaining"] == "0"

        body = r3.json()
        assert body["outcome"] == QueryOutcome.RATE_LIMITED.value
        assert body["reason"] == RateLimitedReason.RATE_LIMIT_EXCEEDED.value
        assert body["error"]["detail"]["limit_scope"] == "burst"
        assert body["error"]["detail"]["tier"] == "sandbox"

        clock.advance(4.0)
        r4 = client.get("/api/v1/query")
        assert r4.status_code == 200
        assert r4.headers["X-RateLimit-Remaining"] == "1"
        assert r4.headers["X-RateLimit-Burst-Remaining"] == "1"

        clock.advance(1.0)
        r5 = client.get("/api/v1/query")
        assert r5.status_code == 200
        assert r5.headers["X-RateLimit-Remaining"] == "0"
        assert r5.headers["X-RateLimit-Burst-Remaining"] == "0"

        clock.advance(6.0)
        r6 = client.get("/api/v1/query")
        assert r6.status_code == 429
        assert r6.json()["error"]["detail"]["limit_scope"] == "sustained"
        assert int(r6.headers["Retry-After"]) >= 40

        clock.advance(48.0)
        r7 = client.get("/api/v1/query")
        assert r7.status_code == 200
        assert r7.headers["X-RateLimit-Tier"] == "sandbox"


def test_bearer_tokens_and_api_keys_resolve_tiers_and_isolate_buckets(
    clock: FakeClock,
) -> None:
    clock.now = 200.0
    app = _build_test_app(clock=clock)

    with TestClient(app, client=("198.51.100.20", 50000)) as client:
        acad_headers = {"Authorization": "Bearer academic_khmer_research_01"}
        for expected_remaining in ("5", "4", "3"):
            resp = client.get("/api/v1/query", headers=acad_headers)
            assert resp.status_code == 200
            assert resp.headers["X-RateLimit-Tier"] == "academic"
            assert resp.headers["X-RateLimit-Limit"] == "6"
            assert resp.headers["X-RateLimit-Remaining"] == expected_remaining

        blocked = client.get("/api/v1/query", headers=acad_headers)
        assert blocked.status_code == 429
        assert blocked.json()["error"]["detail"]["tier"] == "academic"
        assert blocked.json()["error"]["detail"]["limit_scope"] == "burst"

        dev_headers = {"Authorization": "Bearer km_dev_partner_99"}
        dev_resp = client.get("/api/v1/query", headers=dev_headers)
        assert dev_resp.status_code == 200
        assert dev_resp.headers["X-RateLimit-Tier"] == "developer"
        assert dev_resp.headers["X-RateLimit-Limit"] == "10"
        assert dev_resp.headers["X-RateLimit-Burst-Limit"] == "5"
        assert dev_resp.headers["X-RateLimit-Burst-Remaining"] == "4"

        unknown_resp = client.get(
            "/api/v1/query", headers={"Authorization": "Bearer random_unknown_token"}
        )
        assert unknown_resp.status_code == 200
        assert unknown_resp.headers["X-RateLimit-Tier"] == "sandbox"

        both_resp = client.get(
            "/api/v1/query",
            headers={
                "X-API-Key": "dev_explicit_key_1",
                "Authorization": "Bearer academic_should_not_win",
            },
        )
        assert both_resp.status_code == 200
        assert both_resp.headers["X-RateLimit-Tier"] == "developer"


def test_x_client_tier_header_ignored_by_default_and_honored_only_when_enabled(
    clock: FakeClock,
) -> None:
    clock.now = 300.0

    strict_app = _build_test_app(clock=clock, allow_tier_header_override=False)
    with TestClient(strict_app, client=("198.51.100.30", 50000)) as strict_client:
        resp = strict_client.get(
            "/api/v1/query", headers={"X-Client-Tier": "developer"}
        )
        assert resp.status_code == 200
        assert resp.headers["X-RateLimit-Tier"] == "sandbox"

    override_app = _build_test_app(clock=clock, allow_tier_header_override=True)
    with TestClient(override_app, client=("198.51.100.30", 50000)) as override_client:
        resp_override = override_client.get(
            "/api/v1/query", headers={"X-Client-Tier": "academic"}
        )
        assert resp_override.status_code == 200
        assert resp_override.headers["X-RateLimit-Tier"] == "academic"


def test_trusted_proxy_forwarding_vs_untrusted_peer_spoofing(clock: FakeClock) -> None:
    clock.now = 400.0
    app = _build_test_app(clock=clock)

    with TestClient(app, client=("127.0.0.1", 50000)) as trusted_client:
        assert (
            trusted_client.get(
                "/api/v1/query", headers={"X-Forwarded-For": "203.0.113.1"}
            ).status_code
            == 200
        )
        assert (
            trusted_client.get(
                "/api/v1/query", headers={"X-Forwarded-For": "203.0.113.1"}
            ).status_code
            == 200
        )
        assert (
            trusted_client.get(
                "/api/v1/query", headers={"X-Forwarded-For": "203.0.113.1"}
            ).status_code
            == 429
        )
        assert (
            trusted_client.get(
                "/api/v1/query", headers={"X-Forwarded-For": "203.0.113.2"}
            ).status_code
            == 200
        )

    with TestClient(app, client=("198.51.100.99", 50000)) as untrusted_client:
        assert (
            untrusted_client.get(
                "/api/v1/query", headers={"X-Forwarded-For": "10.0.0.1"}
            ).status_code
            == 200
        )
        assert (
            untrusted_client.get(
                "/api/v1/query", headers={"X-Forwarded-For": "10.0.0.2"}
            ).status_code
            == 200
        )
        assert (
            untrusted_client.get(
                "/api/v1/query", headers={"X-Forwarded-For": "10.0.0.3"}
            ).status_code
            == 429
        )


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/health"),
        ("GET", "/docs"),
        ("GET", "/api/v1/admin/curate-telemetry"),
        ("POST", "/api/v1/events/trigger"),
        ("POST", "/api/v1/batch/run"),
        ("POST", "/curate/next"),
        ("GET", "/internal/metrics"),
        ("POST", "/ollama/generate"),
        ("POST", "/embeddings/encode"),
        ("OPTIONS", "/api/v1/query"),
    ],
)
def test_bypass_routes_and_options_are_never_rate_limited(
    clock: FakeClock, method: str, path: str
) -> None:
    clock.now = 500.0
    app = _build_test_app(
        clock=clock,
        policies={
            ClientTier.SANDBOX: TierPolicy(
                burst_limit=1,
                burst_window_seconds=60.0,
                sustained_limit=1,
                sustained_window_seconds=60.0,
            ),
        },
    )

    with TestClient(app, client=("198.51.100.55", 50000)) as client:
        for _ in range(5):
            resp = client.request(method, path)
            assert resp.status_code == 200
            assert "X-RateLimit-Limit" not in resp.headers
            assert "X-RateLimit-Remaining" not in resp.headers
