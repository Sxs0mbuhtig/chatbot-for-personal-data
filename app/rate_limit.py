from __future__ import annotations

import asyncio
import hashlib
import os
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import Enum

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
    """Dual-window (burst + sustained) request limits per caller bucket."""

    burst_limit: int
    burst_window_seconds: float
    sustained_limit: int
    sustained_window_seconds: float = 60.0

    def __post_init__(self) -> None:
        if self.burst_limit < 1:
            raise ValueError("burst_limit must be >= 1")
        if self.sustained_limit < 1:
            raise ValueError("sustained_limit must be >= 1")
        if self.burst_window_seconds <= 0:
            raise ValueError("burst_window_seconds must be > 0")
        if self.sustained_window_seconds <= 0:
            raise ValueError("sustained_window_seconds must be > 0")


def build_default_tier_policies_from_env() -> dict[ClientTier, TierPolicy]:
    """Build tier burst + sustained policies from environment variables with safe defaults."""
    return {
        ClientTier.SANDBOX: TierPolicy(
            burst_limit=int(os.getenv("RATE_LIMIT_SANDBOX_BURST", "10")),
            burst_window_seconds=float(
                os.getenv("RATE_LIMIT_SANDBOX_BURST_WINDOW", "5.0")
            ),
            sustained_limit=int(os.getenv("RATE_LIMIT_SANDBOX_SUSTAINED", "60")),
            sustained_window_seconds=float(
                os.getenv("RATE_LIMIT_SANDBOX_SUSTAINED_WINDOW", "60.0")
            ),
        ),
        ClientTier.ACADEMIC: TierPolicy(
            burst_limit=int(os.getenv("RATE_LIMIT_ACADEMIC_BURST", "30")),
            burst_window_seconds=float(
                os.getenv("RATE_LIMIT_ACADEMIC_BURST_WINDOW", "5.0")
            ),
            sustained_limit=int(os.getenv("RATE_LIMIT_ACADEMIC_SUSTAINED", "300")),
            sustained_window_seconds=float(
                os.getenv("RATE_LIMIT_ACADEMIC_SUSTAINED_WINDOW", "60.0")
            ),
        ),
        ClientTier.DEVELOPER: TierPolicy(
            burst_limit=int(os.getenv("RATE_LIMIT_DEVELOPER_BURST", "60")),
            burst_window_seconds=float(
                os.getenv("RATE_LIMIT_DEVELOPER_BURST_WINDOW", "5.0")
            ),
            sustained_limit=int(os.getenv("RATE_LIMIT_DEVELOPER_SUSTAINED", "900")),
            sustained_window_seconds=float(
                os.getenv("RATE_LIMIT_DEVELOPER_SUSTAINED_WINDOW", "60.0")
            ),
        ),
    }


def _key_fingerprint(api_key: str) -> str:
    """Return a short non-reversible digest so raw API keys are not kept in memory keys."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def _extract_bearer_token(request: Request) -> str:
    auth_header = (request.headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return ""


def extract_client_ip(
    request: Request,
    trusted_proxies: Iterable[str] = ("127.0.0.1", "::1", "192.168.200.1"),
) -> str:
    """Extract client IP, honoring forwarded headers only from trusted proxies."""
    peer_ip = (
        request.client.host if request.client and request.client.host else "unknown"
    )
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
    *,
    allow_tier_header_override: bool = False,
) -> tuple[ClientTier, str]:
    """
    Resolve caller tier and rate-limit bucket key:
    - API key (`X-API-Key` or `Authorization: Bearer`):
        - `acad_*` / `academic_*` -> ACADEMIC (`key:academic:<hash>`)
        - `dev_*` / `developer_*` / `km_dev_*` -> DEVELOPER (`key:developer:<hash>`)
    - Optional explicit tier header (`X-Client-Tier`) only when explicitly enabled
    - Default: unauthenticated SANDBOX keyed by resolved client IP (`sandbox:<ip>`)
    """
    credential = (
        request.headers.get("X-API-Key") or ""
    ).strip() or _extract_bearer_token(request)
    if credential:
        lower_key = credential.lower()
        fp = _key_fingerprint(credential)
        if lower_key.startswith(("acad_", "academic_")):
            return ClientTier.ACADEMIC, f"key:academic:{fp}"
        if lower_key.startswith(("dev_", "developer_", "km_dev_")):
            return ClientTier.DEVELOPER, f"key:developer:{fp}"

    client_ip = extract_client_ip(request, trusted_proxies)
    if allow_tier_header_override:
        explicit_tier = (request.headers.get("X-Client-Tier") or "").strip().lower()
        if explicit_tier == ClientTier.ACADEMIC.value:
            return ClientTier.ACADEMIC, f"tier:academic:{client_ip}"
        if explicit_tier == ClientTier.DEVELOPER.value:
            return ClientTier.DEVELOPER, f"tier:developer:{client_ip}"

    return ClientTier.SANDBOX, f"sandbox:{client_ip}"


class PublicRateLimitMiddleware(BaseHTTPMiddleware):
    """
    API/gateway-level rate limiter for public query routes.

    Enforces dual burst + sustained windows per tier while bypassing health,
    docs, and internal/batch/Ollama/embedding routes so internal pacing stays intact.
    """

    def __init__(
        self,
        app,
        policies: dict[ClientTier, TierPolicy] | None = None,
        trusted_proxies: Iterable[str] = ("127.0.0.1", "::1", "192.168.200.1"),
        bypass_prefixes: tuple[str, ...] = (
            "/api/v1/admin/curate-telemetry",
            "/api/v1/events/trigger",
            "/api/v1/batch",
            "/curate",
            "/internal/",
            "/ollama",
            "/embeddings",
            "/health",
            "/docs",
            "/redoc",
            "/openapi.json",
        ),
        clock: Callable[[], float] = time.monotonic,
        allow_tier_header_override: bool = False,
    ) -> None:
        super().__init__(app)
        self.policies = policies or build_default_tier_policies_from_env()
        self.trusted_proxies = tuple(trusted_proxies)
        self.bypass_prefixes = tuple(bypass_prefixes)
        self._clock = clock
        self._allow_tier_header_override = allow_tier_header_override
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    def _is_internal_or_bypassed(self, path: str) -> bool:
        return path in {"/health", "/healthz", "/metrics"} or any(
            path.startswith(prefix) for prefix in self.bypass_prefixes
        )

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        if (
            os.getenv("PYTEST_CURRENT_TEST")
            and os.getenv("KM_TEST_ENFORCE_RATE_LIMIT") != "1"
        ):
            return await call_next(request)
        if request.method == "OPTIONS" or self._is_internal_or_bypassed(path):
            return await call_next(request)

        tier, bucket_key = resolve_client_tier_and_key(
            request,
            self.trusted_proxies,
            allow_tier_header_override=self._allow_tier_header_override,
        )
        policy = self.policies.get(tier, self.policies[ClientTier.SANDBOX])
        now = self._clock()

        retry_after_seconds: int | None = None
        limit_scope: str | None = None
        remaining_sustained: int = policy.sustained_limit
        remaining_burst: int = policy.burst_limit

        async with self._lock:
            timestamps = self._buckets[bucket_key]
            max_window = max(
                policy.burst_window_seconds, policy.sustained_window_seconds
            )
            cutoff = now - max_window
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            burst_cutoff = now - policy.burst_window_seconds
            burst_timestamps = [ts for ts in timestamps if ts > burst_cutoff]
            burst_count = len(burst_timestamps)
            sustained_count = len(timestamps)

            if burst_count >= policy.burst_limit:
                oldest_in_burst = burst_timestamps[0]
                retry_after_seconds = max(
                    1, int(policy.burst_window_seconds - (now - oldest_in_burst)) + 1
                )
                limit_scope = "burst"
            elif sustained_count >= policy.sustained_limit:
                oldest_in_sustained = timestamps[0]
                retry_after_seconds = max(
                    1,
                    int(policy.sustained_window_seconds - (now - oldest_in_sustained))
                    + 1,
                )
                limit_scope = "sustained"
            else:
                timestamps.append(now)
                remaining_sustained = max(
                    0, policy.sustained_limit - (sustained_count + 1)
                )
                remaining_burst = max(0, policy.burst_limit - (burst_count + 1))

            if not timestamps:
                self._buckets.pop(bucket_key, None)

        if retry_after_seconds is not None:
            envelope = QueryResponseEnvelope(
                outcome=QueryOutcome.RATE_LIMITED,
                reason=RateLimitedReason.RATE_LIMIT_EXCEEDED.value,
                data=None,
                error=ErrorPayload(
                    code=RateLimitedReason.RATE_LIMIT_EXCEEDED.value,
                    message=(
                        f"Rate limit ({limit_scope}) exceeded for '{tier.value}' client tier; "
                        f"retry after {retry_after_seconds}s"
                    ),
                    detail={
                        "tier": tier.value,
                        "limit_scope": limit_scope,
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
                    "X-RateLimit-Burst-Limit": str(policy.burst_limit),
                    "X-RateLimit-Burst-Remaining": "0",
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Tier"] = tier.value
        response.headers["X-RateLimit-Limit"] = str(policy.sustained_limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining_sustained)
        response.headers["X-RateLimit-Burst-Limit"] = str(policy.burst_limit)
        response.headers["X-RateLimit-Burst-Remaining"] = str(remaining_burst)
        return response


def attach_public_rate_limiter(
    app: FastAPI,
    *,
    enabled: bool | None = None,
    policies: dict[ClientTier, TierPolicy] | None = None,
    trusted_proxies: Iterable[str] | None = None,
    bypass_prefixes: Iterable[str] | None = None,
    clock: Callable[[], float] | None = None,
    allow_tier_header_override: bool = False,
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

    resolved_policies = (
        policies if policies is not None else build_default_tier_policies_from_env()
    )
    kwargs: dict[str, object] = {"policies": resolved_policies}
    if trusted_proxies is not None:
        kwargs["trusted_proxies"] = tuple(trusted_proxies)
    if bypass_prefixes is not None:
        kwargs["bypass_prefixes"] = tuple(bypass_prefixes)
    if clock is not None:
        kwargs["clock"] = clock
    if allow_tier_header_override:
        kwargs["allow_tier_header_override"] = True

    app.add_middleware(PublicRateLimitMiddleware, **kwargs)
    return app


attach_public_rate_limit_middleware = attach_public_rate_limiter
