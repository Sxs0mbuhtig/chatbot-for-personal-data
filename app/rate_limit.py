from __future__ import annotations

import asyncio
import os
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Deque, Dict, Iterable, Optional, Tuple

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.schemas import (
    ErrorPayload,
    QueryOutcome,
    QueryResponseEnvelope,
    RateLimitedReason,
)


class ClientTier(str, Enum):
    """Public API caller tiers with distinct burst and sustained rate limits."""

    SANDBOX = "sandbox"
    ACADEMIC = "academic"
    DEVELOPER = "developer"


@dataclass(frozen=True)
class TierPolicy:
    """Burst (short window) and sustained (minute window) request caps per client key."""

    burst_limit: int
    burst_window_seconds: float
    sustained_limit: int
    sustained_window_seconds: float = 60.0


def build_default_tier_policies_from_env() -> Dict[ClientTier, TierPolicy]:
    """Build tier burst + sustained policies from environment variables with safe defaults."""
    return {
        ClientTier.SANDBOX: TierPolicy(
            burst_limit=int(os.getenv("RATE_LIMIT_SANDBOX_BURST", "10")),
            burst_window_seconds=float(os.getenv("RATE_LIMIT_SANDBOX_BURST_WINDOW", "5.0")),
            sustained_limit=int(os.getenv("RATE_LIMIT_SANDBOX_SUSTAINED", "60")),
            sustained_window_seconds=float(os.getenv("RATE_LIMIT_SANDBOX_SUSTAINED_WINDOW", "60.0")),
        ),
        ClientTier.ACADEMIC: TierPolicy(
            burst_limit=int(os.getenv("RATE_LIMIT_ACADEMIC_BURST", "30")),
            burst_window_seconds=float(os.getenv("RATE_LIMIT_ACADEMIC_BURST_WINDOW", "5.0")),
            sustained_limit=int(os.getenv("RATE_LIMIT_ACADEMIC_SUSTAINED", "300")),
            sustained_window_seconds=float(os.getenv("RATE_LIMIT_ACADEMIC_SUSTAINED_WINDOW", "60.0")),
        ),
        ClientTier.DEVELOPER: TierPolicy(
            burst_limit=int(os.getenv("RATE_LIMIT_DEVELOPER_BURST", "60")),
            burst_window_seconds=float(os.getenv("RATE_LIMIT_DEVELOPER_BURST_WINDOW", "5.0")),
            sustained_limit=int(os.getenv("RATE_LIMIT_DEVELOPER_SUSTAINED", "900")),
            sustained_window_seconds=float(os.getenv("RATE_LIMIT_DEVELOPER_SUSTAINED_WINDOW", "60.0")),
        ),
    }


def extract_client_ip(
    request: Request,
    trusted_proxies: Iterable[str] = ("127.0.0.1", "::1", "192.168.200.1"),
) -> str:
    """Extract client IP, honoring forwarded headers only from trusted proxies."""
    peer_ip = request.client.host if request.client and request.client.host else "unknown"
    trusted_set = {ip.strip() for ip in trusted_proxies if ip and ip.strip()}

    if peer_ip in trusted_set:
        xff = (request.headers.get("X-Forwarded-For") or "").strip()
        if xff:
            first_hop = xff.split(",")[0].strip()
            if first_hop:
                return first_hop
        x_real_ip = (request.headers.get("X-Real-IP") or "").strip()
        if x_real_ip:
            return x_real_ip

    return peer_ip


def resolve_client_tier_and_key(
    request: Request,
    trusted_proxies: Iterable[str] = ("127.0.0.1", "::1", "192.168.200.1"),
) -> Tuple[ClientTier, str]:
    """
    Resolve caller tier and rate-limit bucket key from headers:
      - X-API-Key: academic_* / acad_* -> ACADEMIC tier; dev_* / developer_* / km_dev_* -> DEVELOPER tier
      - X-Client-Tier: explicit override when valid and no key overrides it
      - Default: unauthenticated SANDBOX keyed by resolved client IP
    """
    api_key = (request.headers.get("X-API-Key") or "").strip()
    if api_key:
        lower_key = api_key.lower()
        if lower_key.startswith(("acad_", "academic_")):
            return ClientTier.ACADEMIC, f"key:academic:{api_key}"
        if lower_key.startswith(("dev_", "developer_", "km_dev_")):
            return ClientTier.DEVELOPER, f"key:developer:{api_key}"

    client_ip = extract_client_ip(request, trusted_proxies)
    explicit_tier = (request.headers.get("X-Client-Tier") or "").strip().lower()
    if explicit_tier == ClientTier.ACADEMIC.value:
        return ClientTier.ACADEMIC, f"tier:academic:{client_ip}"
    if explicit_tier == ClientTier.DEVELOPER.value:
        return ClientTier.DEVELOPER, f"tier:developer:{client_ip}"

    return ClientTier.SANDBOX, f"sandbox:{client_ip}"


class PublicRateLimitMiddleware(BaseHTTPMiddleware):
    """
    API/gateway-level rate limiter for public query routes.

    Bypasses internal batch curation, webhook triggers, internal/Ollama/embedding
    paths, and health/docs endpoints so internal LLM/embedding pacing stays isolated.
    """

    def __init__(
        self,
        app,
        policies: Optional[Dict[ClientTier, TierPolicy]] = None,
        trusted_proxies: Iterable[str] = ("127.0.0.1", "::1", "192.168.200.1"),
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
        self.policies = policies or build_default_tier_policies_from_env()
        self.trusted_proxies = tuple(trusted_proxies)
        self.bypass_prefixes = bypass_prefixes
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    def _is_internal_or_bypassed(self, path: str) -> bool:
        return any(path.startswith(prefix) for prefix in self.bypass_prefixes)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        if request.method == "OPTIONS" or self._is_internal_or_bypassed(path):
            return await call_next(request)

        tier, bucket_key = resolve_client_tier_and_key(request, self.trusted_proxies)
        policy = self.policies.get(tier, self.policies[ClientTier.SANDBOX])
        now = time.monotonic()

        retry_after_seconds: Optional[int] = None
        remaining_sustained: int = policy.sustained_limit

        async with self._lock:
            timestamps = self._buckets[bucket_key]
            max_window = max(policy.burst_window_seconds, policy.sustained_window_seconds)
            cutoff = now - max_window
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            burst_cutoff = now - policy.burst_window_seconds
            burst_count = sum(1 for ts in timestamps if ts > burst_cutoff)
            sustained_count = len(timestamps)

            if burst_count >= policy.burst_limit:
                oldest_in_burst = next(ts for ts in timestamps if ts > burst_cutoff)
                retry_after_seconds = max(1, int(policy.burst_window_seconds - (now - oldest_in_burst)) + 1)
            elif sustained_count >= policy.sustained_limit:
                oldest_in_sustained = timestamps[0]
                retry_after_seconds = max(1, int(policy.sustained_window_seconds - (now - oldest_in_sustained)) + 1)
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
                    message=f"Rate limit exceeded for '{tier.value}' client tier; retry after {retry_after_seconds}s",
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


def attach_public_rate_limiter(
    app: FastAPI,
    *,
    enabled: Optional[bool] = None,
    policies: Optional[Dict[ClientTier, TierPolicy]] = None,
    trusted_proxies: Optional[Iterable[str]] = None,
    bypass_prefixes: Optional[Iterable[str]] = None,
) -> FastAPI:
    """
    Attach PublicRateLimitMiddleware to the FastAPI app while preserving internal batch/LLM pacing.

    Controlled via PUBLIC_RATE_LIMIT_ENABLED (defaults to true).
    """
    if enabled is None:
        enabled = os.getenv("PUBLIC_RATE_LIMIT_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
    if not enabled:
        return app

    resolved_policies = policies if policies is not None else build_default_tier_policies_from_env()
    kwargs = {"policies": resolved_policies}
    if trusted_proxies is not None:
        kwargs["trusted_proxies"] = tuple(trusted_proxies)
    if bypass_prefixes is not None:
        kwargs["bypass_prefixes"] = tuple(bypass_prefixes)

    app.add_middleware(PublicRateLimitMiddleware, **kwargs)
    return app
