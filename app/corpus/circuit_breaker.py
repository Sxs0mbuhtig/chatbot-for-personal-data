import time
import asyncio
import logging
from typing import Callable, Any, List, Optional

logger = logging.getLogger("km_lexicon.circuit_breaker")

class CircuitBreakerOpenException(Exception):
    """Raised when the circuit breaker is OPEN and rejecting calls."""
    pass


class TypesenseCircuitBreaker:
    """Circuit Breaker pattern with exponential backoff and dead-letter queue fallback."""

    def __init__(self, failure_threshold: int = 3, recovery_timeout: int = 60):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failure_count = 0
        self.state = "CLOSED"  # CLOSED, OPEN, HALF-OPEN
        self.last_failure_time = 0.0
        self.dead_letter_queue: list[dict[str, Any]] = []

    def record_success(self):
        """Reset failure counter and close circuit on success."""
        if self.state != "CLOSED":
            logger.info("Circuit breaker recovered. State transitioned to CLOSED.")
        self.failure_count = 0
        self.state = "CLOSED"

    def record_failure(self, payload: Optional[Any] = None):
        """Increment failure count, trip circuit if threshold reached, and push to DLQ."""
        self.failure_count += 1
        self.last_failure_time = time.time()

        if payload is not None:
            self.dead_letter_queue.append({"payload": payload, "timestamp": self.last_failure_time})
            logger.warning(f"Payload pushed to dead-letter queue. DLQ size: {len(self.dead_letter_queue)}")

        if self.failure_count >= self.failure_threshold:
            self.state = "OPEN"
            logger.error(f"Circuit breaker tripped to OPEN! Failure threshold ({self.failure_threshold}) reached.")

    def allow_request(self) -> bool:
        """Determine if a request is allowed based on state and recovery timeout."""
        if self.state == "CLOSED":
            return True

        if self.state == "OPEN":
            if time.time() - self.last_failure_time > self.recovery_timeout:
                self.state = "HALF-OPEN"
                logger.info("Recovery timeout elapsed. Circuit breaker entering HALF-OPEN state.")
                return True
            return False

        if self.state == "HALF-OPEN":
            return True

        return False

    async def execute(self, func: Callable[..., Any], *args, **kwargs) -> Any:
        """Execute a synchronous or asynchronous operation protected by the circuit breaker."""
        if not self.allow_request():
            logger.warning("Circuit breaker is OPEN. Rejecting sync call and falling back to DLQ.")
            if args:
                self.record_failure(payload=args[0])
            raise CircuitBreakerOpenException("Typesense search index is temporarily unavailable. Request blocked by Circuit Breaker.")

        try:
            if asyncio.iscoroutinefunction(func):
                result = await func(*args, **kwargs)
            else:
                result = func(*args, **kwargs)

            self.record_success()
            return result
        except Exception as e:
            payload = args[0] if args else None
            self.record_failure(payload=payload)
            logger.error(f"Typesense synchronization call failed: {e}")
            raise
