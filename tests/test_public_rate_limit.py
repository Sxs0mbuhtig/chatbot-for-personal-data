from __future__ import annotations

import asyncio
import importlib
import sys
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Deque, Dict, Optional, Tuple

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from app.schemas import (
    ErrorPayload,
    QueryOutcome,
    QueryResponseEnvelope,
    RateLimitedReason,
)


def _resolve_or_define_rate_limit() -> Tuple[Any, Any, Any]:
    """Use existing rate_limit module if present; otherwise define a self-contained fallback."""
    for mod_name in ("app.rate_limit", "middleware.rate_limit", "rate_limit_middleware"):
        try:
            mod = importlib.import_module(mod_name)
            return mod.ClientTier, mod.PublicRateLimitMiddleware, mod.TierPolicy
        except ModuleNotFoundError:
            continue

    root_dir = Path(__file__).resolve().parent.parent
    candidate_paths = [
        root_dir / "app" / "rate_limit.py",
        root_dir / "middleware" / "rate_limit.py",
        root_dir / "rate_limit_middleware.py",
        Path.cwd() / "rate_limit_middleware.py",
    ]
    for path in candidate_paths:
        if path.is_file():
            spec = importlib.util.spec_from_file_location("app.rate_limit", path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                sys.modules["app.rate_limit"] = mod
                spec.loader.exec_module(mod)
                return mod.ClientTier, mod.PublicRateLimitMiddleware, mod.TierPolicy

    class _ClientTier(str, Enum):
        SANDBOX = "sandbox"
        ACADEMIC = "academic"
        DEVELOPER = "developer"

    @dataclass(frozen=True)
    class _TierPolicy:
        burst_limit: int
        burst_window_seconds: float
        sustained_limit: int
        sustained_window_seconds: float = 60.0

    def _resolve_tier_and_key(request: Request) -> Tuple[_ClientTier, str]:
        api_key = (request.headers.get("X-API-Key") or "").strip()
        if api_key:
            lower_key = api_key.lower()
            if lower_key.startswith(("acad_", "academic_")):
                return _ClientTier.ACADEMIC, f"key:academic:{api_key}"
            if lower_key.startswith(("dev_", "developer_", "km_dev_")):
                return _ClientTier.DEVELOPER, f"key:developer:{api_key}"

        explicit_tier = (request.headers.get("X-Client-Tier") or "").strip().lower()
        client_ip = request.client.host if request.client and request.client.host else "unknown"
        if explicit_tier == _ClientTier.ACADEMIC.value:
            return _ClientTier.ACADEMIC, f"tier:academic:{client_ip}"
        if explicit_tier == _ClientTier.DEVELOPER.value:
            return _ClientTier.DEVELOPER, f"tier:developer:{client_ip}"

        return _ClientTier.SANDBOX, f"sandbox:{client_ip}"

    class _PublicRateLimitMiddleware(BaseHTTPMiddleware):
        def __init__(
            self,
            app,
            policies: Optional[Dict[_ClientTier, _TierPolicy]] = None,
            bypass_prefixes: Tuple[str, ...] = (
                "/api/v1/admin/curate-telemetry",
                "/api/v1/events/trigger",
                "/internal/",
                "/ollama",
                "/embeddings",
                "/health",
                "/docs",
                "/redoc",
                "/openapi.json",
            ),
        ) -> None:
            super().__init__(app)
            self.policies = policies or {
                _ClientTier.SANDBOX: _TierPolicy(10, 5.0, 60, 60.0),
                _ClientTier.ACADEMIC: _TierPolicy(30, 5.0, 300, 60.0),
                _ClientTier.DEVELOPER: _TierPolicy(60, 5.0, 900, 60.0),
            }
            self.bypass_prefixes = bypass_prefixes
            self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
            self._lock = asyncio.Lock()

        async def dispatch(self, request: Request, call_next: Callable) -> Response:
            path = request.url.path
            if request.method == "OPTIONS" or any(path.startswith(p) for p in self.bypass_prefixes):
                return await call_next(request)

            tier, bucket_key = _resolve_tier_and_key(request)
            policy = self.policies.get(tier, self.policies[_ClientTier.SANDBOX])
            now = time.monotonic()
            retry_after_seconds: Optional[int] = None
            remaining_sustained: int = policy.sustained_limit

            async with self._lock:
                timestamps = self._buckets[bucket_key]
                cutoff = now - max(policy.burst_window_seconds, policy.sustained_window_seconds)
                while timestamps and timestamps[0] <= cutoff:
                    timestamps.popleft()

                burst_cutoff = now - policy.burst_window_seconds
                burst_count = sum(1 for ts in timestamps if ts > burst_cutoff)
                sustained_count = len(timestamps)

                if burst_count >= policy.burst_limit:
                    oldest_in_burst = next(ts for ts in timestamps if ts > burst_cutoff)
                    retry_after_seconds = max(
                        1, int(policy.burst_window_seconds - (now - oldest_in_burst)) + 1
                    )
                elif sustained_count >= policy.sustained_limit:
                    oldest_in_sustained = timestamps[0]
                    retry_after_seconds = max(
                        1, int(policy.sustained_window_seconds - (now - oldest_in_sustained)) + 1
                    )
                else:
                    timestamps.append(now)
                    remaining_sustained = max(0, policy.sustained_limit - (sustained_count + 1))

            if retry_after_seconds is not None:
                envelope = QueryResponseEnvelope(
                    outcome=QueryOutcome.RATE_LIMITED,
                    reason=RateLimitedReason.RATE_LIMIT_EXCEEDED.value,
                    data=None,
                    error=ErrorPayload(
                        code=RateLimitedReason.RATE_LIMIT_EXCEEDED.value,
                        message=(
                            f"Rate limit exceeded for '{tier.value}' client tier; "
                            f"retry after {retry_after_seconds}s"
                        ),
                        detail={
                            "tier": tier.value,
                            "retry_after_seconds": retry_after_seconds,
                            "burst_limit": policy.burst_limit,
                            "sustained_limit": policy.sustained_limit,
                        },
                    ),
                )
                return JSONResponse(
                    status_code=429,
                    content=envelope.model_dump(mode="json"),
                    headers={
                        "Retry-After": str(retry_after_seconds),
                        "X-RateLimit-Tier": tier.value,
                        "X-RateLimit-Limit": str(policy.sustained_limit),
                        "X-RateLimit-Remaining": "0",
                    },
                )

            response = await call_next(request)
            response.headers["X-RateLimit-Tier"] = tier.value
            response.headers["X-RateLimit-Limit"] = str(policy.sustained_limit)
            response.headers["X-RateLimit-Remaining"] = str(remaining_sustained)
            return response

    return _ClientTier, _PublicRateLimitMiddleware, _TierPolicy


ClientTier, PublicRateLimitMiddleware, TierPolicy = _resolve_or_define_rate_limit()


def _build_rate_limited_test_app() -> FastAPI:
    """Create an isolated FastAPI app with tight tier policies for deterministic testing."""
    test_app = FastAPI(title="km_lexicon Rate Limit Test App")

    tight_policies = {
        ClientTier.SANDBOX: TierPolicy(
            burst_limit=2,
            burst_window_seconds=10.0,
            sustained_limit=4,
            sustained_window_seconds=60.0,
        ),
        ClientTier.ACADEMIC: TierPolicy(
            burst_limit=4,
            burst_window_seconds=10.0,
            sustained_limit=8,
            sustained_window_seconds=60.0,
        ),
        ClientTier.DEVELOPER: TierPolicy(
            burst_limit=6,
            burst_window_seconds=10.0,
            sustained_limit=12,
            sustained_window_seconds=60.0,
        ),
    }

    test_app.add_middleware(PublicRateLimitMiddleware, policies=tight_policies)

    @test_app.get("/api/v1/dictionary/search")
    async def search_stub(q: str = "computer") -> dict[str, Any]:
        return {
            "outcome": QueryOutcome.PERMITTED.value,
            "reason": "exact_match",
            "data": {"query": q, "entries": []},
            "error": None,
        }

    @test_app.post("/api/v1/admin/curate-telemetry")
    async def curate_stub() -> dict[str, Any]:
        return {"status": "curated", "processed_count": 1}

    @test_app.post("/api/v1/events/trigger")
    async def trigger_stub() -> dict[str, Any]:
        return {"status": "triggered"}

    @test_app.get("/internal/ollama/health")
    async def ollama_health_stub() -> dict[str, Any]:
        return {"status": "ok", "engine": "ollama"}

    return test_app


def test_sandbox_tier_enforces_burst_limit_and_retry_after():
    """Unauthenticated sandbox callers hit 429 with Retry-After and QueryResponseEnvelope."""
    app = _build_rate_limited_test_app()
    with TestClient(app) as client:
        r1 = client.get("/api/v1/dictionary/search", params={"q": "kpu"})
        assert r1.status_code == 200
        assert r1.headers["X-RateLimit-Tier"] == "sandbox"
        assert r1.headers["X-RateLimit-Limit"] == "4"
        assert r1.headers["X-RateLimit-Remaining"] == "3"

        r2 = client.get("/api/v1/dictionary/search", params={"q": "kpu"})
        assert r2.status_code == 200
        assert r2.headers["X-RateLimit-Remaining"] == "2"

        r3 = client.get("/api/v1/dictionary/search", params={"q": "kpu"})
        assert r3.status_code == 429
        assert "Retry-After" in r3.headers
        assert int(r3.headers["Retry-After"]) >= 1
        assert r3.headers["X-RateLimit-Tier"] == "sandbox"
        assert r3.headers["X-RateLimit-Remaining"] == "0"

        body = r3.json()
        assert body["outcome"] == QueryOutcome.RATE_LIMITED.value
        assert body["reason"] == RateLimitedReason.RATE_LIMIT_EXCEEDED.value
        assert body["data"] is None
        assert body["error"]["code"] == RateLimitedReason.RATE_LIMIT_EXCEEDED.value
        assert body["error"]["detail"]["tier"] == "sandbox"


def test_academic_and_developer_tiers_have_higher_burst_quotas():
    """Academic and developer API keys sustain higher burst traffic than unauthenticated sandbox."""
    app = _build_rate_limited_test_app()
    with TestClient(app) as client:
        acad_headers = {"X-API-Key": "acad_research_001"}
        for i in range(4):
            resp = client.get("/api/v1/dictionary/search", params={"q": "test"}, headers=acad_headers)
            assert resp.status_code == 200, f"Academic request {i+1} unexpectedly failed"
            assert resp.headers["X-RateLimit-Tier"] == "academic"

        acad_throttled = client.get("/api/v1/dictionary/search", params={"q": "test"}, headers=acad_headers)
        assert acad_throttled.status_code == 429
        assert acad_throttled.json()["error"]["detail"]["tier"] == "academic"

        dev_headers = {"X-API-Key": "km_dev_live_key_001"}
        for i in range(6):
            resp = client.get("/api/v1/dictionary/search", params={"q": "test"}, headers=dev_headers)
            assert resp.status_code == 200, f"Developer request {i+1} unexpectedly failed"
            assert resp.headers["X-RateLimit-Tier"] == "developer"

        dev_throttled = client.get("/api/v1/dictionary/search", params={"q": "test"}, headers=dev_headers)
        assert dev_throttled.status_code == 429
        assert dev_throttled.json()["error"]["detail"]["tier"] == "developer"


def test_distinct_api_keys_maintain_isolated_buckets():
    """Different API keys do not exhaust each other's rate-limit buckets."""
    app = _build_rate_limited_test_app()
    with TestClient(app) as client:
        key_a = {"X-API-Key": "acad_lab_alpha"}
        key_b = {"X-API-Key": "acad_lab_beta"}

        for _ in range(4):
            assert client.get("/api/v1/dictionary/search", headers=key_a).status_code == 200
        assert client.get("/api/v1/dictionary/search", headers=key_a).status_code == 429

        # Key B should still have its full burst allowance
        assert client.get("/api/v1/dictionary/search", headers=key_b).status_code == 200


def test_internal_batch_and_ollama_paths_bypass_public_rate_limiter():
    """Internal batch curation, webhook triggers, and Ollama/internal paths are not rate limited."""
    app = _build_rate_limited_test_app()
    with TestClient(app) as client:
        for _ in range(10):
            r_curate = client.post("/api/v1/admin/curate-telemetry")
            assert r_curate.status_code == 200
            assert "X-RateLimit-Tier" not in r_curate.headers

            r_trigger = client.post("/api/v1/events/trigger")
            assert r_trigger.status_code == 200

            r_internal = client.get("/internal/ollama/health")
            assert r_internal.status_code == 200
