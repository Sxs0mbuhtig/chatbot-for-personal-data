from __future__ import annotations

from typing import Any

import pytest

import conftest as km_conftest
from conftest import assert_non_empty_string_outcome

try:
    from reference_python_validation_module import extract_reason_enums_by_outcome
except ImportError:
    extract_reason_enums_by_outcome = None  # type: ignore[assignment]


def _extract_outcome_reason_map(contract: dict[str, Any]) -> dict[str, list[str]]:
    """Extract mapping of outcome values to reason code lists from an OpenAPI contract."""
    for holder in (km_conftest,):
        fn = getattr(holder, "extract_reason_enums_by_outcome", None)
        if callable(fn):
            result = fn(contract)
            if isinstance(result, dict):
                return {str(k): [str(v) for v in vals] for k, vals in result.items()}

    if callable(extract_reason_enums_by_outcome):
        result = extract_reason_enums_by_outcome(contract)
        if isinstance(result, dict):
            return {str(k): [str(v) for v in vals] for k, vals in result.items()}

    mapping: dict[str, list[str]] = {}
    schemas = contract.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        return mapping

    for schema_name, schema_obj in schemas.items():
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

        if isinstance(reason_enum, list):
            if isinstance(outcome_enum, list) and outcome_enum:
                for outcome_val in outcome_enum:
                    mapping[str(outcome_val)] = [str(item) for item in reason_enum]
            else:
                mapping[str(schema_name)] = [str(item) for item in reason_enum]

    return mapping


def _schema_has_empty_reason_enum(contract: dict[str, Any]) -> bool:
    """Return True if any schema in the OpenAPI contract declares an empty reason enum."""
    schemas = contract.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        return False

    for schema_obj in schemas.values():
        if not isinstance(schema_obj, dict):
            continue
        props = schema_obj.get("properties", {})
        if not isinstance(props, dict):
            continue
        reason_prop = props.get("reason")
        if isinstance(reason_prop, dict) and "enum" in reason_prop:
            reason_enum = reason_prop.get("enum")
            if isinstance(reason_enum, list) and len(reason_enum) == 0:
                return True
    return False


def _validate_extracted_reason_map(
    extracted: dict[str, list[str]],
    *,
    case_label: str,
    contract: dict[str, Any] | None = None,
) -> None:
    """Assert that extracted outcome-to-reason mappings are non-empty and well-formed."""
    if contract is not None and _schema_has_empty_reason_enum(contract):
        raise AssertionError(
            f"Empty reason enum detected in OpenAPI schema for '{case_label}'"
        )

    assert isinstance(extracted, dict) and len(extracted) > 0, (
        f"Expected non-empty outcome-to-reason mapping for '{case_label}'"
    )

    for outcome_key, reason_codes in extracted.items():
        validated_outcome = assert_non_empty_string_outcome(
            {"outcome": outcome_key},
            fixture_name=f"{case_label}.outcome[{outcome_key}]",
        )
        assert validated_outcome == outcome_key

        assert isinstance(reason_codes, list) and len(reason_codes) > 0, (
            f"Empty or invalid reason enum for '{case_label}' under outcome '{outcome_key}'"
        )

        seen: set[str] = set()
        for code in reason_codes:
            assert isinstance(code, str) and bool(code.strip()), (
                f"Blank or invalid reason code {code!r} for '{case_label}' under outcome '{outcome_key}'"
            )
            assert code == code.strip(), (
                f"Reason code '{code}' for '{case_label}' under outcome '{outcome_key}' has stray whitespace"
            )
            assert code not in seen, (
                f"Duplicate reason code '{code}' for '{case_label}' under outcome '{outcome_key}'"
            )
            seen.add(code)


def test_reason_code_enum_extraction_and_outcome_mapping(
    openapi_contract: dict[str, Any],
) -> None:
    """Verify valid OpenAPI contracts yield non-empty, unique, non-blank reason codes per outcome."""
    extracted = _extract_outcome_reason_map(openapi_contract)
    _validate_extracted_reason_map(
        extracted,
        case_label="openapi_contract",
        contract=openapi_contract,
    )


@pytest.mark.parametrize(
    ("case_label", "broken_contract"),
    [
        (
            "empty_reason_enum",
            {
                "openapi": "3.1.0",
                "paths": {},
                "components": {
                    "schemas": {
                        "RefusedResponse": {
                            "type": "object",
                            "properties": {
                                "outcome": {"type": "string", "enum": ["refused"]},
                                "reason": {"type": "string", "enum": []},
                            },
                        }
                    }
                },
            },
        ),
        (
            "blank_reason_code",
            {
                "openapi": "3.1.0",
                "paths": {},
                "components": {
                    "schemas": {
                        "RefusedResponse": {
                            "type": "object",
                            "properties": {
                                "outcome": {"type": "string", "enum": ["refused"]},
                                "reason": {"type": "string", "enum": ["   "]},
                            },
                        }
                    }
                },
            },
        ),
    ],
    ids=["empty_reason_enum", "blank_reason_code"],
)
def test_malformed_reason_enums_fail_validation(
    case_label: str,
    broken_contract: dict[str, Any],
) -> None:
    """Verify broken OpenAPI reason enums fail validation even when external extraction is non-empty."""
    extracted = _extract_outcome_reason_map(broken_contract)
    with pytest.raises(AssertionError):
        _validate_extracted_reason_map(
            extracted,
            case_label=case_label,
            contract=broken_contract,
        )
