from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import assert_non_empty_string_outcome

try:
    from reference_python_validation_module import extract_reason_enums_by_outcome
except ImportError:
    extract_reason_enums_by_outcome = None  # type: ignore[assignment]

DICTIONARY_SEARCH_PATHS: tuple[str, ...] = (
    "/api/v1/dictionary/search",
    "/dictionary/search",
)

NON_PERMITTED_REQUEST_CASES: list[tuple[str, dict[str, Any]]] = [
    (
        "guard_refused_query",
        {"q": ""},
    ),
    (
        "rate_limited_probe",
        {"q": "computer", "simulate_rate_limit": "1"},
    ),
]


def _find_registered_dictionary_search_path(client: TestClient) -> str | None:
    """Return a registered GET dictionary search route from client.app.routes if mounted."""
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


def _allowed_reasons_for_outcome(
    openapi_contract: dict[str, Any],
    outcome: str,
) -> set[str]:
    if callable(extract_reason_enums_by_outcome):
        reasons_map = extract_reason_enums_by_outcome(openapi_contract)
        if isinstance(reasons_map, dict) and outcome in reasons_map:
            return {str(item) for item in reasons_map[outcome]}
    return set()


@pytest.mark.parametrize(
    ("case_label", "query_params"),
    NON_PERMITTED_REQUEST_CASES,
    ids=[label for label, _ in NON_PERMITTED_REQUEST_CASES],
)
def test_non_permitted_dictionary_outcome_and_reason_code(
    client: TestClient,
    openapi_contract: dict[str, Any],
    case_label: str,
    query_params: dict[str, Any],
) -> None:
    target_path = _find_registered_dictionary_search_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary search GET route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_SEARCH_PATHS!r}"
        )

    response = client.get(target_path, params=query_params)
    assert response.status_code in {200, 400, 403, 422, 429}, (
        f"Unexpected status {response.status_code} for non-permitted case "
        f"'{case_label}' at '{target_path}': {response.text}"
    )

    body: dict[str, Any] = response.json()
    outcome = assert_non_empty_string_outcome(
        body,
        fixture_name=f"GET {target_path} [{case_label}]",
    )
    assert outcome != "permitted", (
        f"Expected non-permitted outcome for '{case_label}', got {outcome!r}"
    )

    assert "reason" in body, (
        f"Non-permitted response for '{case_label}' missing required 'reason' field"
    )
    reason = body["reason"]
    assert isinstance(reason, str) and bool(reason.strip()), (
        f"Non-permitted response for '{case_label}' must have non-empty string "
        f"'reason', got {reason!r}"
    )

    allowed_reasons = _allowed_reasons_for_outcome(openapi_contract, outcome)
    if allowed_reasons:
        assert reason in allowed_reasons, (
            f"For '{case_label}' with outcome '{outcome}', reason {reason!r} is not "
            f"in OpenAPI enum {sorted(allowed_reasons)}"
        )

    assert "entries" not in body or body["entries"] in (None, []), (
        f"Non-permitted response for '{case_label}' should not return populated "
        f"'entries': {body.get('entries')!r}"
    )
