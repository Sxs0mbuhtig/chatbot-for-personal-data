from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import conftest as km_conftest
from conftest import assert_non_empty_string_outcome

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


def _find_registered_dictionary_search_path(client: TestClient) -> str | None:
    """Return a registered GET dictionary search path from client.app.routes if present."""
    app = getattr(client, "app", None)
    routes = getattr(app, "routes", ()) if app is not None else ()
    registered_get_paths = [
        getattr(route, "path")
        for route in routes
        if isinstance(getattr(route, "path", None), str)
        and "GET" in {str(m).upper() for m in (getattr(route, "methods", None) or ())}
    ]
    for candidate in DICTIONARY_SEARCH_PATHS:
        if candidate in registered_get_paths:
            return candidate
    for path in sorted(registered_get_paths):
        if "dictionary" in path and "search" in path:
            return path
    return None


def _get_extracted_reason_enums(contract: dict[str, Any]) -> dict[str, set[str]]:
    for holder in (km_conftest,):
        fn = getattr(holder, "extract_reason_enums_by_outcome", None)
        if callable(fn):
            raw = fn(contract)
            if isinstance(raw, dict):
                return {str(k): {str(item) for item in v} for k, v in raw.items()}

    if callable(extract_reason_enums_by_outcome):
        raw = extract_reason_enums_by_outcome(contract)
        if isinstance(raw, dict):
            return {str(k): {str(item) for item in v} for k, v in raw.items()}

    mapping: dict[str, set[str]] = {}
    schemas = contract.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        return mapping

    for schema_obj in schemas.values():
        if not isinstance(schema_obj, dict):
            continue
        props = schema_obj.get("properties", {})
        if not isinstance(props, dict):
            continue

        outcome_enum = (
            props.get("outcome", {}).get("enum")
            if isinstance(props.get("outcome"), dict)
            else None
        )
        reason_enum = (
            props.get("reason", {}).get("enum")
            if isinstance(props.get("reason"), dict)
            else None
        )
        if isinstance(outcome_enum, list) and isinstance(reason_enum, list):
            for outcome_val in outcome_enum:
                mapping.setdefault(str(outcome_val), set()).update(
                    str(code) for code in reason_enum
                )

    return mapping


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
    allowed_by_outcome = _get_extracted_reason_enums(openapi_contract)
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
