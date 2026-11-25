from __future__ import annotations
from extract_reason_enums_by_outcome import load_openapi_document as _canon_load_openapi_document, _resolve_ref as _canon__resolve_ref, extract_reason_enums_by_outcome as _canon_extract_reason_enums_by_outcome, reasons_by_outcome as _canon_reasons_by_outcome
from extract_reason_enums_by_outcome import load_openapi_document as _canon_load_openapi_document, _resolve_ref as _canon__resolve_ref, extract_reason_enums_by_outcome as _canon_extract_reason_enums_by_outcome

import json
from pathlib import Path
from typing import Any

import pytest
import yaml


def load_openapi_document(*args, **kwargs):
    return _canon_load_openapi_document(*args, **kwargs)


def _resolve_ref(*args, **kwargs):
    return _canon__resolve_ref(*args, **kwargs)


def extract_reason_enums_by_outcome(*args, **kwargs):
    return _canon_extract_reason_enums_by_outcome(*args, **kwargs)


def assert_reason_in_outcome_enum(
    payload: dict[str, Any],
    outcome: str,
    reasons_by_outcome: dict[str, list[str]],
) -> None:
    allowed = reasons_by_outcome.get(outcome, [])
    reason = payload.get("reason")
    assert isinstance(reason, str) and reason in allowed, (
        f"Unlisted reason {reason!r} for outcome '{outcome}'; allowed: {allowed}"
    )


def reasons_by_outcome(*args, **kwargs):
    return _canon_reasons_by_outcome(*args, **kwargs)


@pytest.mark.parametrize(
    "outcome",
    ["permitted", "guard-refused", "rate-limited"],
)
def test_unlisted_reason_code_is_rejected(
    outcome: str,
    reasons_by_outcome: dict[str, list[str]],
) -> None:
    allowed_reasons = reasons_by_outcome[outcome]
    unlisted_reason = "unlisted_unknown_reason"
    assert unlisted_reason not in allowed_reasons

    sample_payload = {
        "outcome": outcome,
        "reason": unlisted_reason,
    }

    with pytest.raises(AssertionError, match="Unlisted reason"):
        assert_reason_in_outcome_enum(sample_payload, outcome, reasons_by_outcome)
