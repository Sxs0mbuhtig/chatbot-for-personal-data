from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
GUARD_REFUSED_FIXTURES = sorted(FIXTURES_DIR.glob("guard-refused*.json"))
RATE_LIMITED_FIXTURES = sorted(FIXTURES_DIR.glob("rate-limited*.json"))

INVALID_STRING_VALUES: list[tuple[str, Any]] = [
    ("none", None),
    ("int", 429),
    ("bool", False),
    ("list", ["rate_limit_exceeded"]),
    ("dict", {"code": "rate_limit_exceeded"}),
    ("empty", ""),
    ("spaces_only", "   "),
    ("tab_newline", "\t\n"),
]


def assert_non_permitted_outcome_payload(
    payload: dict[str, Any],
    expected_outcome: str,
    fixture_name: str,
) -> None:
    assert "outcome" in payload, (
        f"Fixture '{fixture_name}' missing required 'outcome' field"
    )
    outcome = payload["outcome"]
    assert isinstance(outcome, str) and bool(outcome.strip()), (
        f"Fixture '{fixture_name}' field 'outcome' must be a non-empty string, "
        f"got {outcome!r}"
    )
    assert outcome == expected_outcome, (
        f"Fixture '{fixture_name}' has outcome {outcome!r}, expected {expected_outcome!r}"
    )

    assert "reason" in payload, (
        f"Fixture '{fixture_name}' missing required 'reason' field"
    )
    reason = payload["reason"]
    assert isinstance(reason, str) and bool(reason.strip()), (
        f"Fixture '{fixture_name}' field 'reason' must be a non-empty string, "
        f"got {reason!r}"
    )


@pytest.mark.parametrize(
    "fixture_path",
    GUARD_REFUSED_FIXTURES,
    ids=lambda path: path.name,
)
def test_guard_refused_fixture_payload_is_valid(fixture_path: Path) -> None:
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Fixture '{fixture_path.name}' must contain a top-level JSON object"
    )
    assert_non_permitted_outcome_payload(
        payload,
        expected_outcome="guard-refused",
        fixture_name=fixture_path.name,
    )


@pytest.mark.parametrize(
    "fixture_path",
    RATE_LIMITED_FIXTURES,
    ids=lambda path: path.name,
)
def test_rate_limited_fixture_payload_is_valid(fixture_path: Path) -> None:
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Fixture '{fixture_path.name}' must contain a top-level JSON object"
    )
    assert_non_permitted_outcome_payload(
        payload,
        expected_outcome="rate-limited",
        fixture_name=fixture_path.name,
    )


@pytest.mark.parametrize(
    "expected_outcome",
    ["guard-refused", "rate-limited"],
    ids=["guard-refused", "rate-limited"],
)
@pytest.mark.parametrize(
    "missing_field",
    ["outcome", "reason"],
    ids=["missing-outcome", "missing-reason"],
)
def test_non_permitted_payload_missing_required_field_is_rejected(
    expected_outcome: str,
    missing_field: str,
) -> None:
    base_payload: dict[str, Any] = {
        "outcome": expected_outcome,
        "reason": (
            "guard_rejected_query"
            if expected_outcome == "guard-refused"
            else "rate_limit_exceeded"
        ),
    }
    incomplete_payload = {
        key: value for key, value in base_payload.items() if key != missing_field
    }

    with pytest.raises(
        AssertionError,
        match=f"missing required '{missing_field}' field",
    ):
        assert_non_permitted_outcome_payload(
            incomplete_payload,
            expected_outcome=expected_outcome,
            fixture_name=f"synthetic-{expected_outcome}-{missing_field}.json",
        )


@pytest.mark.parametrize(
    "expected_outcome",
    ["guard-refused", "rate-limited"],
    ids=["guard-refused", "rate-limited"],
)
@pytest.mark.parametrize(
    ("bad_label", "bad_reason"),
    INVALID_STRING_VALUES,
    ids=[label for label, _ in INVALID_STRING_VALUES],
)
def test_non_permitted_payload_invalid_reason_type_or_blank_is_rejected(
    expected_outcome: str,
    bad_label: str,
    bad_reason: Any,
) -> None:
    payload: dict[str, Any] = {
        "outcome": expected_outcome,
        "reason": bad_reason,
    }

    with pytest.raises(
        AssertionError,
        match="must be a non-empty string",
    ):
        assert_non_permitted_outcome_payload(
            payload,
            expected_outcome=expected_outcome,
            fixture_name=f"synthetic-{expected_outcome}-reason-{bad_label}.json",
        )
