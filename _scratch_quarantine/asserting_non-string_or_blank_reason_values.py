from __future__ import annotations

from typing import Any

import pytest

INVALID_REASON_VALUES: list[tuple[str, Any]] = [
    ("none", None),
    ("int", 123),
    ("bool", True),
    ("list", ["query_permitted"]),
    ("dict", {"reason": "query_permitted"}),
    ("empty_str", ""),
    ("spaces_only", "   "),
    ("whitespace_chars", " \t\n "),
]


def assert_reason_in_outcome_enum(
    payload: dict[str, Any],
    outcome: str,
    reasons_by_outcome: dict[str, list[str]],
) -> None:
    allowed = reasons_by_outcome.get(outcome, [])
    reason = payload.get("reason")
    is_valid = isinstance(reason, str) and bool(reason.strip()) and reason in allowed
    assert is_valid, (
        f"Unlisted or invalid reason {reason!r} for outcome '{outcome}'; allowed: {allowed}"
    )


@pytest.fixture
def reasons_by_outcome() -> dict[str, list[str]]:
    return {
        "permitted": ["query_permitted"],
        "guard-refused": ["guard_rejected_query", "upstream_gateway_unavailable"],
        "rate-limited": ["rate_limit_exceeded"],
    }


@pytest.mark.parametrize(
    ("case_label", "bad_reason"),
    INVALID_REASON_VALUES,
    ids=[label for label, _ in INVALID_REASON_VALUES],
)
@pytest.mark.parametrize(
    "outcome",
    ["permitted", "guard-refused", "rate-limited"],
)
def test_non_string_or_blank_reason_is_rejected(
    case_label: str,
    bad_reason: Any,
    outcome: str,
    reasons_by_outcome: dict[str, list[str]],
) -> None:
    payload = {
        "outcome": outcome,
        "reason": bad_reason,
    }

    with pytest.raises(AssertionError, match="Unlisted or invalid reason"):
        assert_reason_in_outcome_enum(payload, outcome, reasons_by_outcome)
