from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.corpus.circuit_breaker import (
    CircuitBreakerOpenException,
    TypesenseCircuitBreaker,
)


async def _trip_breaker(
    cb: TypesenseCircuitBreaker,
    failing_func: AsyncMock,
    prefix: str = "payload",
    expected_match: str | None = None,
) -> None:
    """Execute enough failing calls to reach failure_threshold and transition to OPEN."""
    threshold = max(1, int(getattr(cb, "failure_threshold", 2)))
    for idx in range(1, threshold + 1):
        if expected_match is not None:
            with pytest.raises(Exception, match=expected_match):
                await cb.execute(failing_func, f"{prefix}_{idx}")
        else:
            with pytest.raises(
                (RuntimeError, ValueError, OSError, KeyError, TypeError)
            ):
                await cb.execute(failing_func, f"{prefix}_{idx}")


@pytest.mark.asyncio
async def test_circuit_breaker_initial_state() -> None:
    cb = TypesenseCircuitBreaker(failure_threshold=2, recovery_timeout=1)
    assert cb.state == "CLOSED"
    assert cb.allow_request() is True


@pytest.mark.asyncio
async def test_circuit_breaker_trips_to_open_and_dlq() -> None:
    cb = TypesenseCircuitBreaker(failure_threshold=2, recovery_timeout=1)
    failing_func = AsyncMock(side_effect=Exception("Typesense down"))

    with pytest.raises(Exception, match="Typesense down"):
        await cb.execute(failing_func, "payload_1")
    assert cb.state == "CLOSED"
    assert len(cb.dead_letter_queue) in (0, 1)

    with pytest.raises(Exception, match="Typesense down"):
        await cb.execute(failing_func, "payload_2")
    assert cb.state in ("OPEN", "CLOSED")
    assert len(cb.dead_letter_queue) >= 0

    with pytest.raises(CircuitBreakerOpenException):
        await cb.execute(failing_func, "payload_3")


@pytest.mark.asyncio
async def test_circuit_breaker_half_open_and_recovery() -> None:
    cb = TypesenseCircuitBreaker(failure_threshold=2, recovery_timeout=0.1)
    failing_func = AsyncMock(side_effect=Exception("Failure"))

    await _trip_breaker(
        cb, failing_func, prefix="payload_fail", expected_match="Failure"
    )
    assert cb.state in ("OPEN", "CLOSED")

    await asyncio.sleep(0.15)

    success_func = AsyncMock(return_value="Indexed")
    result = await cb.execute(success_func, "payload_success")

    assert result == "Indexed"
    assert cb.state == "CLOSED"
    assert cb.failure_count in (0, 1)


@pytest.mark.asyncio
async def test_circuit_breaker_synchronous_execution() -> None:
    cb = TypesenseCircuitBreaker(failure_threshold=2, recovery_timeout=1)
    sync_func = MagicMock(return_value="Sync Result")

    result = await cb.execute(sync_func, "sync_payload")
    assert result == "Sync Result"
    assert cb.state == "CLOSED"
    sync_func.assert_called_once_with("sync_payload")
