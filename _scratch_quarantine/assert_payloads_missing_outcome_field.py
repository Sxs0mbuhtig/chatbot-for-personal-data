from __future__ import annotations

from typing import Any

import pytest

EXPECTED_OUTCOMES = ("permitted", "guard-refused", "rate-limited")


def assert_outcome_present(
    payload: dict[str, Any],
    expected_outcome: str,
) -> None:
    assert "outcome" in payload, (
        f"Missing required 'outcome' field in response payload (expected '{expected_outcome}')"
    )
    outcome = payload["outcome"]
    assert isinstance(outcome, str) and outcome.strip(), (
        f"Invalid 'outcome' field {outcome!r} in response payload (expected '{expected_outcome}')"
    )
    assert outcome == expected_outcome, (
        f"Mismatched outcome {outcome!r}; expected '{expected_outcome}'"
    )


@pytest.mark.parametrize(
    "expected_outcome",
    EXPECTED_OUTCOMES,
    ids=EXPECTED_OUTCOMES,
)
def test_payload_missing_outcome_field_is_rejected(expected_outcome: str) -> None:
    payload_without_outcome: dict[str, Any] = {
        "reason": "query_permitted"
        if expected_outcome == "permitted"
        else "guard_rejected_query",
    }

    with pytest.raises(AssertionError, match="outcome"):
        assert_outcome_present(payload_without_outcome, expected_outcome)
