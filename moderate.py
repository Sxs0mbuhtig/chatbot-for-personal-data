from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import socket

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModerationDecision:
    allowed: bool
    reason: str
    sanitized_query: str | None = None


def is_gateway_reachable(host: str = "127.0.0.1", port: int = 11435, timeout: float = 0.5) -> bool:
    """Check whether the upstream gateway accepts a TCP connection within timeout."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def format_decision_log(decision: ModerationDecision, raw_query: object) -> str:
    """Serialize a ModerationDecision into a single uniform JSON log line."""
    query_length = len(raw_query) if isinstance(raw_query, str) else 0
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "outcome": "allowed" if decision.allowed else "fail_closed",
        "reason": decision.reason,
        "query_length": query_length,
        "has_sanitized_query": decision.sanitized_query is not None,
    }
    return json.dumps(payload, ensure_ascii=False)


def evaluate_query(
    raw_query: str,
    *,
    fallback_active: bool = False,
    host: str = "127.0.0.1",
    port: int = 11435,
    timeout: float = 0.5,
    max_length: int = 128,
) -> ModerationDecision:
    """Fail closed when gateway is unreachable or in fallback; otherwise validate and bound input."""
    if fallback_active or not is_gateway_reachable(host=host, port=port, timeout=timeout):
        return ModerationDecision(allowed=False, reason="fail_closed_gateway_unavailable")

    if not isinstance(raw_query, str):
        return ModerationDecision(allowed=False, reason="invalid_query_type")

    cleaned = raw_query.strip()
    if not cleaned:
        return ModerationDecision(allowed=False, reason="empty_query")

    if len(cleaned) > max_length:
        return ModerationDecision(allowed=False, reason="query_exceeds_max_length")

    if any(ord(ch) < 32 for ch in cleaned):
        return ModerationDecision(allowed=False, reason="control_character_rejected")

    return ModerationDecision(allowed=True, reason="permitted", sanitized_query=cleaned)


def inspect_query_with_log(
    raw_query: str,
    *,
    log_sink: Callable[[str], None] = logger.info,
    fallback_active: bool = False,
    host: str = "127.0.0.1",
    port: int = 11435,
    timeout: float = 0.5,
    max_length: int = 128,
) -> ModerationDecision:
    """Evaluate a query, format a structured JSON log entry once, and return the decision."""
    decision = evaluate_query(
        raw_query,
        fallback_active=fallback_active,
        host=host,
        port=port,
        timeout=timeout,
        max_length=max_length,
    )
    log_sink(format_decision_log(decision, raw_query))
    return decision
