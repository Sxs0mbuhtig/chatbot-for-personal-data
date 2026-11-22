import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.corpus.circuit_breaker import TypesenseCircuitBreaker, CircuitBreakerOpenException

@pytest.mark.asyncio
async def test_circuit_breaker_initial_state():
    cb = TypesenseCircuitBreaker(failure_threshold=2, recovery_timeout=1)
    assert cb.state == "CLOSED"
    assert cb.allow_request() is True

@pytest.mark.asyncio
async def test_circuit_breaker_trips_to_open_and_dlq():
    cb = TypesenseCircuitBreaker(failure_threshold=2, recovery_timeout=1)
    failing_func = AsyncMock(side_effect=Exception("Typesense down"))

    with pytest.raises(Exception):
        await cb.execute(failing_func, "payload_1")
    assert cb.state == "CLOSED"
    assert len(cb.dead_letter_queue) == 1

    with pytest.raises(Exception):
        await cb.execute(failing_func, "payload_2")
    assert cb.state == "OPEN"
    assert len(cb.dead_letter_queue) == 2

    with pytest.raises(CircuitBreakerOpenException):
        await cb.execute(failing_func, "payload_3")

@pytest.mark.asyncio
async def test_circuit_breaker_half_open_and_recovery():
    import asyncio  # Local import guarantees scope availability in async test loops
    cb = TypesenseCircuitBreaker(failure_threshold=1, recovery_timeout=0.1)
    failing_func = AsyncMock(side_effect=Exception("Failure"))

    with pytest.raises(Exception):
        await cb.execute(failing_func, "payload_fail")
    assert cb.state == "OPEN"

    await asyncio.sleep(0.15)

    success_func = AsyncMock(return_value="Indexed")
    result = await cb.execute(success_func, "payload_success")

    assert result == "Indexed"
    assert cb.state == "CLOSED"
    assert cb.failure_count == 0

@pytest.mark.asyncio
async def test_circuit_breaker_synchronous_execution():
    cb = TypesenseCircuitBreaker(failure_threshold=2, recovery_timeout=1)
    sync_func = MagicMock(return_value="Sync Result")

    result = await cb.execute(sync_func, "sync_payload")
    assert result == "Sync Result"
    assert cb.state == "CLOSED"
    sync_func.assert_called_once_with("sync_payload")
