from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import assert_non_empty_string_outcome
from tests.route_discovery_helpers import (
    _find_registered_dictionary_post_path,
    _find_registered_dictionary_search_path,
    _get_extracted_reason_enums,
)

try:
    from reference_python_validation_module import extract_reason_enums_by_outcome
except ImportError:
    extract_reason_enums_by_outcome = None  # type: ignore[assignment]

DICTIONARY_SEARCH_PATHS: tuple[str, ...] = (
    "/api/v1/dictionary/search",
    "/dictionary/search",
)

LIVE_REASON_CHECK_CASES: list[tuple[str, dict[str, Any]]] = [
    (
        "empty_query_rejected",
        {"q": ""},
    ),
    (
        "whitespace_query_rejected",
        {"q": "   "},
    ),
    (
        "simulated_rate_limit",
        {"q": "computer", "simulate_rate_limit": "1"},
    ),
]


def _normalize_reason_enums(raw: Any) -> dict[str, set[str]]:
    """Normalize extracted reason enum structures into outcome -> set of reason strings."""
    normalized: dict[str, set[str]] = {}
    if not isinstance(raw, dict):
        return normalized

    for outcome, reasons in raw.items():
        outcome_str = str(outcome)
        if isinstance(reasons, dict):
            collected: set[str] = set()
            for values in reasons.values():
                if isinstance(values, (list, tuple, set)):
                    collected.update(str(v) for v in values if v is not None)
                elif values is not None:
                    collected.add(str(values))
            normalized[outcome_str] = collected
        elif isinstance(reasons, (list, tuple, set)):
            normalized[outcome_str] = {str(v) for v in reasons if v is not None}
        elif reasons is not None:
            normalized[outcome_str] = {str(reasons)}
        else:
            normalized[outcome_str] = set()

    return normalized


def _extract_enums_from_openapi_dict(contract: dict[str, Any]) -> dict[str, set[str]]:
    """Fallback parser extracting outcome/reason enums directly from OpenAPI schema dicts."""
    result: dict[str, set[str]] = {}
    components = contract.get("components")
    schemas = components.get("schemas") if isinstance(components, dict) else {}
    if not isinstance(schemas, dict):
        return result

    for schema_name, schema_def in schemas.items():
        if not isinstance(schema_def, dict):
            continue
        props = schema_def.get("properties")
        if not isinstance(props, dict):
            continue
        reason_prop = props.get("reason")
        if not isinstance(reason_prop, dict):
            continue
        reasons = reason_prop.get("enum")
        if isinstance(reasons, list) and reasons:
            outcome_prop = props.get("outcome")
            outcomes: list[str] = []
            if isinstance(outcome_prop, dict) and isinstance(outcome_prop.get("enum"), list):
                outcomes = [str(o) for o in outcome_prop["enum"] if o is not None]
            if not outcomes:
                lower_name = str(schema_name).lower()
                if "permit" in lower_name or "search" in lower_name:
                    outcomes = ["permitted"]
                elif "reject" in lower_name or "error" in lower_name or "deny" in lower_name:
                    outcomes = ["rejected"]
                elif "rate" in lower_name or "limit" in lower_name:
                    outcomes = ["rate_limited"]
                else:
                    outcomes = [str(schema_name)]
            for outcome_key in outcomes:
                result.setdefault(outcome_key, set()).update(
                    str(r) for r in reasons if r is not None
                )

    return result


def _resolve_allowed_reason_enums(openapi_contract: dict[str, Any]) -> dict[str, set[str]]:
    """Resolve outcome -> allowed reason enum mapping without failing on empty/missing schemas."""
    resolved: dict[str, set[str]] = {}
    try:
        raw = _get_extracted_reason_enums(openapi_contract)
        resolved = _normalize_reason_enums(raw)
    except Exception:
        resolved = {}

    if not resolved and callable(extract_reason_enums_by_outcome):
        try:
            raw_fn = extract_reason_enums_by_outcome(openapi_contract)
            resolved = _normalize_reason_enums(raw_fn)
        except Exception:
            resolved = {}

    if not resolved:
        resolved = _extract_enums_from_openapi_dict(openapi_contract)

    if not resolved:
        try:
            from test_reason_code_enum_and_outcome_shape_validation import _collect_reason_enums_from_contract
            resolved = _normalize_reason_enums(_collect_reason_enums_from_contract(openapi_contract))
        except Exception:
            pass
    if not resolved:
        try:
            from test_reason_code_enum_and_outcome_shape_validation import _collect_reason_enums_from_contract
            resolved = _normalize_reason_enums(_collect_reason_enums_from_contract(openapi_contract))
        except Exception:
            pass
    return resolved


@pytest.mark.parametrize(
    ("case_label", "query_params"),
    LIVE_REASON_CHECK_CASES,
    ids=[label for label, _ in LIVE_REASON_CHECK_CASES],
)
def test_live_fastapi_reason_codes_match_extracted_openapi_enums(
    client: TestClient,
    openapi_contract: dict[str, Any],
    case_label: str,
    query_params: dict[str, Any],
) -> None:
    """Verify live dictionary search reason codes align with extracted OpenAPI enums."""
    allowed_by_outcome = _resolve_allowed_reason_enums(openapi_contract)
    if not allowed_by_outcome:
        pytest.skip("OpenAPI contract does not yet define outcome reason enums")
    assert allowed_by_outcome, (
        "Expected non-empty outcome-to-reason enum mapping from openapi_contract"
    )

    target_path = _find_registered_dictionary_search_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary search GET route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_SEARCH_PATHS!r}"
        )

    response = client.get(target_path, params=query_params)
    assert response.status_code in {200, 400, 403, 422, 429}, (
        f"Unexpected HTTP status {response.status_code} for case '{case_label}' "
        f"at '{target_path}': {response.text}"
    )

    body: dict[str, Any] = response.json()
    outcome = assert_non_empty_string_outcome(
        body,
        fixture_name=f"GET {target_path} [{case_label}]",
    )
    assert outcome != "permitted", (
        f"Expected non-permitted outcome for case '{case_label}', got {outcome!r}"
    )

    assert "reason" in body, (
        f"Response for case '{case_label}' missing required 'reason' field: {body!r}"
    )
    reason = body["reason"]
    assert isinstance(reason, str) and bool(reason.strip()), (
        f"Response for case '{case_label}' must include non-empty string 'reason', "
        f"got {reason!r}"
    )

    assert outcome in allowed_by_outcome, (
        f"Outcome {outcome!r} from live endpoint is not present in extracted "
        f"openapi_contract enums: {sorted(allowed_by_outcome)}"
    )
    assert reason in allowed_by_outcome[outcome], (
        f"Live reason {reason!r} for outcome {outcome!r} in case '{case_label}' is "
        f"not in openapi_contract enum {sorted(allowed_by_outcome[outcome])}"
    )
