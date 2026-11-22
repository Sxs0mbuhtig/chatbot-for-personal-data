from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import (
    assert_non_empty_string_outcome,
    assert_permitted_payload_shape,
)

try:
    from reference_python_validation_module import extract_reason_enums_by_outcome
except ImportError:
    extract_reason_enums_by_outcome = None  # type: ignore[assignment]

DICTIONARY_SEARCH_PATHS: tuple[str, ...] = (
    "/api/v1/dictionary/search",
    "/dictionary/search",
)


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


def _collect_reason_enums_from_contract(
    openapi_contract: dict[str, Any],
) -> dict[str, list[str]]:
    if callable(extract_reason_enums_by_outcome):
        extracted = extract_reason_enums_by_outcome(openapi_contract)
        if isinstance(extracted, dict) and extracted:
            return {
                str(outcome): [str(code) for code in codes]
                for outcome, codes in extracted.items()
            }

    schemas = openapi_contract.get("components", {}).get("schemas", {})
    found: dict[str, list[str]] = {}

    if not isinstance(schemas, dict):
        return found

    for schema_name, schema_def in schemas.items():
        if not isinstance(schema_def, dict):
            continue
        props = schema_def.get("properties", {})
        if not isinstance(props, dict):
            continue

        outcome_prop = props.get("outcome", {})
        reason_prop = props.get("reason", {})
        outcome_enum = outcome_prop.get("enum") if isinstance(outcome_prop, dict) else None
        reason_enum = reason_prop.get("enum") if isinstance(reason_prop, dict) else None

        if isinstance(reason_enum, list) and reason_enum:
            if isinstance(outcome_enum, list) and outcome_enum:
                for outcome_val in outcome_enum:
                    found[str(outcome_val)] = [str(code) for code in reason_enum]
            else:
                found[str(schema_name)] = [str(code) for code in reason_enum]

    return found


def test_openapi_contract_outcome_and_reason_code_enums_are_valid(
    openapi_contract: dict[str, Any],
) -> None:
    assert isinstance(openapi_contract, dict) and bool(openapi_contract), (
        "Expected openapi_contract fixture to yield a non-empty contract dictionary"
    )

    reason_enums_by_outcome = _collect_reason_enums_from_contract(openapi_contract)
    assert reason_enums_by_outcome, (
        "Expected at least one outcome -> reason enum mapping in openapi_contract"
    )

    for outcome_name, reason_codes in reason_enums_by_outcome.items():
        envelope_probe = {"outcome": outcome_name}
        validated_outcome = assert_non_empty_string_outcome(
            envelope_probe,
            fixture_name=f"openapi_contract[{outcome_name}]",
        )
        assert validated_outcome == outcome_name

        assert isinstance(reason_codes, list) and len(reason_codes) > 0, (
            f"Outcome '{outcome_name}' must define a non-empty list of reason codes"
        )

        seen_codes: set[str] = set()
        for code in reason_codes:
            assert isinstance(code, str) and bool(code.strip()), (
                f"Reason code for outcome '{outcome_name}' must be a non-empty string, "
                f"got {code!r}"
            )
            assert code == code.strip(), (
                f"Reason code '{code}' for outcome '{outcome_name}' has leading/trailing "
                "whitespace"
            )
            assert code not in seen_codes, (
                f"Duplicate reason code '{code}' found for outcome '{outcome_name}'"
            )
            seen_codes.add(code)


@pytest.mark.parametrize(
    ("query_params", "expect_permitted"),
    [
        ({"q": "computer"}, True),
        ({"q": ""}, False),
    ],
    ids=["permitted_lookup_shape", "non_permitted_query_shape"],
)
def test_endpoint_outcome_and_payload_shape_match_contract(
    client: TestClient,
    openapi_contract: dict[str, Any],
    query_params: dict[str, Any],
    expect_permitted: bool,
) -> None:
    endpoint_path = _find_registered_dictionary_search_path(client)
    if endpoint_path is None:
        pytest.skip(
            "No dictionary search GET route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_SEARCH_PATHS!r}"
        )

    response = client.get(endpoint_path, params=query_params)
    assert response.status_code != 404, (
        f"Unexpected 404 on registered route GET {endpoint_path} params={query_params}: {response.text}"
    )

    body: dict[str, Any] = response.json()

    outcome = assert_non_empty_string_outcome(
        body,
        fixture_name=f"GET {endpoint_path} params={query_params}",
    )
    reason_enums_by_outcome = _collect_reason_enums_from_contract(openapi_contract)

    if expect_permitted:
        assert outcome == "permitted", (
            f"Expected 'permitted' outcome, got {outcome!r} in {body!r}"
        )
        assert_permitted_payload_shape(
            body,
            fixture_name=f"GET {endpoint_path} permitted response",
        )
    else:
        assert outcome != "permitted", (
            f"Expected non-permitted outcome, got {outcome!r} in {body!r}"
        )
        assert "reason" in body and isinstance(body["reason"], str) and body["reason"].strip(), (
            f"Expected non-empty string 'reason' for non-permitted outcome '{outcome}'"
        )
        if outcome in reason_enums_by_outcome:
            assert body["reason"] in reason_enums_by_outcome[outcome], (
                f"Reason {body['reason']!r} not in contract enum for outcome '{outcome}': "
                f"{reason_enums_by_outcome[outcome]}"
            )
