from __future__ import annotations

from typing import Any

import pytest

_MISSING = object()

INVALID_OUTCOME_CASES: list[tuple[str, Any]] = [
    ("missing_key", _MISSING),
    ("none", None),
    ("int", 200),
    ("float", 1.0),
    ("bool", True),
    ("list", ["permitted"]),
    ("dict", {"outcome": "permitted"}),
    ("empty_str", ""),
    ("spaces_only", "   "),
    ("tab_and_newline", " \t\n "),
]


def assert_non_empty_string_outcome(
    payload: dict[str, Any],
    fixture_name: str,
) -> str:
    assert "outcome" in payload, (
        f"Fixture '{fixture_name}' missing required 'outcome' field"
    )
    outcome = payload["outcome"]
    assert isinstance(outcome, str), (
        f"Fixture '{fixture_name}' field 'outcome' must be a string, "
        f"got {type(outcome).__name__}"
    )
    assert bool(outcome.strip()), (
        f"Fixture '{fixture_name}' field 'outcome' must be a non-empty string, "
        f"got {outcome!r}"
    )
    return outcome


@pytest.mark.parametrize(
    ("case_label", "bad_outcome"),
    INVALID_OUTCOME_CASES,
    ids=[label for label, _ in INVALID_OUTCOME_CASES],
)
def test_missing_non_string_or_blank_outcome_is_rejected(
    case_label: str,
    bad_outcome: Any,
) -> None:
    payload: dict[str, Any] = {"reason": "query_permitted"}
    if bad_outcome is not _MISSING:
        payload["outcome"] = bad_outcome

    with pytest.raises(AssertionError):
        assert_non_empty_string_outcome(
            payload,
            fixture_name=f"synthetic-outcome-{case_label}.json",
        )
