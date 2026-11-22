from __future__ import annotations

from typing import Any

import pytest

_MISSING = object()

INVALID_REASON_CASES: list[tuple[str, Any]] = [
    ("missing_key", _MISSING),
    ("none", None),
    ("int", 500),
    ("float", 1.5),
    ("bool", True),
    ("list", ["guard_rejected_query"]),
    ("dict", {"code": "guard_rejected_query"}),
    ("empty_str", ""),
    ("spaces_only", "   "),
    ("tab_and_newline", " \t\n "),
]


def assert_non_empty_string_reason(
    payload: dict[str, Any],
    fixture_name: str,
) -> str:
    assert "reason" in payload, (
        f"Fixture '{fixture_name}' missing required 'reason' field"
    )
    reason = payload["reason"]
    assert isinstance(reason, str), (
        f"Fixture '{fixture_name}' field 'reason' must be a string, "
        f"got {type(reason).__name__}"
    )
    assert bool(reason.strip()), (
        f"Fixture '{fixture_name}' field 'reason' must be a non-empty string, "
        f"got {reason!r}"
    )
    return reason


@pytest.mark.parametrize(
    ("case_label", "bad_reason"),
    INVALID_REASON_CASES,
    ids=[label for label, _ in INVALID_REASON_CASES],
)
def test_missing_non_string_or_blank_reason_is_rejected(
    case_label: str,
    bad_reason: Any,
) -> None:
    payload: dict[str, Any] = {"outcome": "guard-refused"}
    if bad_reason is not _MISSING:
        payload["reason"] = bad_reason

    with pytest.raises(AssertionError):
        assert_non_empty_string_reason(
            payload,
            fixture_name=f"synthetic-reason-{case_label}.json",
        )
