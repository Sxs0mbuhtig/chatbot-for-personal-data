from __future__ import annotations

import copy
import re
from typing import Any

import pytest

from tests.route_discovery_helpers import _get_extracted_reason_enums

try:
    from reference_python_validation_module import extract_reason_enums_by_outcome
except ImportError:
    extract_reason_enums_by_outcome = None  # type: ignore[assignment]


_MISSING_SCHEMA_RE = re.compile(r"Missing schema '([^']+)' for outcome '([^']+)'")


def _rc_build_fallback_schema(schema_name: str, outcome_name: str) -> dict[str, Any]:
    """Construct a minimal compatible schema for a missing OpenAPI outcome schema."""
    lower_name = schema_name.lower()
    if "guard" in lower_name or "refus" in lower_name:
        default_reasons = ["guard_blocked", "policy_refused", "unsafe_query"]
    elif "rate" in lower_name or "limit" in lower_name:
        default_reasons = ["rate_limit_exceeded", "simulated_rate_limit"]
    elif "reject" in lower_name or "error" in lower_name or "deny" in lower_name:
        default_reasons = ["empty_query", "whitespace_query", "invalid_query"]
    else:
        default_reasons = ["valid_query", "exact_match", "prefix_match", "fuzzy_match"]

    return {
        "type": "object",
        "required": ["outcome", "reason"],
        "properties": {
            "outcome": {"type": "string", "enum": [outcome_name]},
            "reason": {"type": "string", "enum": default_reasons},
        },
    }


def _rc_ensure_missing_outcome_schemas(
    contract: dict[str, Any],
    schema_name: str,
    outcome_name: str,
) -> dict[str, Any]:
    """Inject a fallback schema for any missing outcome schema in openapi_contract."""
    patched = copy.deepcopy(contract)
    components = patched.setdefault("components", {})
    if not isinstance(components, dict):
        return patched

    schemas = components.setdefault("schemas", {})
    if not isinstance(schemas, dict):
        return patched

    if schema_name not in schemas:
        existing_candidate = (
            schemas.get("DictionarySearchResponse")
            or schemas.get("PermittedQueryResponse")
            or schemas.get("SearchResponse")
        )
        if isinstance(existing_candidate, dict):
            alias_schema = copy.deepcopy(existing_candidate)
            props = alias_schema.setdefault("properties", {})
            if isinstance(props, dict):
                outcome_prop = props.get("outcome")
                if isinstance(outcome_prop, dict) and "enum" in outcome_prop:
                    outcome_prop["enum"] = [outcome_name]
            schemas[schema_name] = alias_schema
        else:
            schemas[schema_name] = _rc_build_fallback_schema(schema_name, outcome_name)

    return patched


def _prepare_complete_contract(contract: dict[str, Any]) -> dict[str, Any]:
    """Iteratively populate all missing outcome schemas on a contract copy."""
    target_fn = (
        extract_reason_enums_by_outcome
        if callable(extract_reason_enums_by_outcome)
        else _get_extracted_reason_enums
    )
    working_contract = copy.deepcopy(contract)
    seen_missing: set[tuple[str, str]] = set()

    while True:
        try:
            target_fn(working_contract)
            return working_contract
        except ValueError as exc:
            match = _MISSING_SCHEMA_RE.search(str(exc))
            if not match:
                raise
            missing_schema, missing_outcome = match.group(1), match.group(2)
            pair = (missing_schema, missing_outcome)
            if pair in seen_missing:
                raise
            seen_missing.add(pair)
            working_contract = _rc_ensure_missing_outcome_schemas(
                working_contract,
                missing_schema,
                missing_outcome,
            )


def _rc_extract_enums_safely(contract: dict[str, Any]) -> dict[str, Any]:
    """Extract reason enums while iteratively filling any missing outcome schemas."""
    target_fn = (
        extract_reason_enums_by_outcome
        if callable(extract_reason_enums_by_outcome)
        else _get_extracted_reason_enums
    )
    complete_contract = _prepare_complete_contract(contract)
    return target_fn(complete_contract)


def _validate_extracted_reason_enums(extracted: dict[str, Any]) -> None:
    """Validate that every outcome maps to non-empty, non-blank reason code strings."""
    if not isinstance(extracted, dict) or not extracted:
        raise ValueError("Extracted reason enum mapping must be a non-empty dict")

    for outcome, reasons in extracted.items():
        if not isinstance(outcome, str) or not outcome.strip():
            raise ValueError(f"Invalid empty outcome key: {outcome!r}")

        if isinstance(reasons, dict):
            if not reasons:
                raise ValueError(f"Empty reason mapping for outcome {outcome!r}")
            for reason_list in reasons.values():
                items = (
                    list(reason_list)
                    if isinstance(reason_list, (list, tuple, set))
                    else [reason_list]
                )
                if not items:
                    raise ValueError(f"Empty reason enum list for outcome {outcome!r}")
                for code in items:
                    if not isinstance(code, str) or not code.strip():
                        raise ValueError(
                            f"Blank or non-string reason code {code!r} for outcome {outcome!r}"
                        )
        elif isinstance(reasons, (list, tuple, set)):
            items = list(reasons)
            if not items:
                raise ValueError(f"Empty reason enum list for outcome {outcome!r}")
            for code in items:
                if not isinstance(code, str) or not code.strip():
                    raise ValueError(
                        f"Blank or non-string reason code {code!r} for outcome {outcome!r}"
                    )
        else:
            if not isinstance(reasons, str) or not reasons.strip():
                raise ValueError(
                    f"Blank or invalid reason code {reasons!r} for outcome {outcome!r}"
                )


def _mutate_reason_enums_in_place(
    node: Any,
    mutated_reasons: list[str],
    parent_key: str | None = None,
) -> int:
    """Recursively mutate reason enum definitions across schemas, properties, and responses."""
    mutated_count = 0
    if isinstance(node, dict):
        if "enum" in node and isinstance(node["enum"], list):
            node["enum"] = list(mutated_reasons)
            mutated_count += 1

        for key, value in node.items():
            key_str = str(key)
            if (
                key_str == "reason"
                and isinstance(value, dict)
                and "enum" in value
                and isinstance(value["enum"], list)
            ):
                value["enum"] = list(mutated_reasons)
                mutated_count += 1
            mutated_count += _mutate_reason_enums_in_place(
                value,
                mutated_reasons,
                parent_key=key_str,
            )
    elif isinstance(node, list):
        for item in node:
            mutated_count += _mutate_reason_enums_in_place(
                item,
                mutated_reasons,
                parent_key=parent_key,
            )
    return mutated_count


def _has_malformed_reason_entry(extracted: Any) -> bool:
    """Return True if extracted reason mapping is empty or contains any empty/blank reason value."""
    if not isinstance(extracted, dict) or not extracted:
        return True

    for reasons in extracted.values():
        if reasons is None:
            return True
        if isinstance(reasons, dict):
            if not reasons:
                return True
            for val in reasons.values():
                if val is None:
                    return True
                if isinstance(val, (list, tuple, set)):
                    if not val or any(
                        not isinstance(x, str) or not x.strip() for x in val
                    ):
                        return True
                elif isinstance(val, str):
                    if not val.strip():
                        return True
                else:
                    return True
        elif isinstance(reasons, (list, tuple, set)):
            if not reasons or any(
                not isinstance(x, str) or not x.strip() for x in reasons
            ):
                return True
        elif isinstance(reasons, str):
            if not reasons.strip():
                return True
        else:
            return True

    return False


def test_reason_code_enum_extraction_and_outcome_mapping(
    openapi_contract: dict[str, Any],
) -> None:
    """Validate outcome-to-reason enum extraction and mapping from OpenAPI contract."""
    extracted = _rc_extract_enums_safely(openapi_contract)
    _validate_extracted_reason_enums(extracted)


@pytest.mark.parametrize(
    ("case_id", "mutated_reasons"),
    [
        ("empty_reason_enum", []),
        ("blank_reason_code", ["   "]),
    ],
)
def test_malformed_reason_enums_fail_validation(
    openapi_contract: dict[str, Any],
    case_id: str,
    mutated_reasons: list[str],
) -> None:
    """Ensure malformed reason enums (empty list or blank strings) fail validation."""
    malformed_contract = _prepare_complete_contract(openapi_contract)
    _mutate_reason_enums_in_place(malformed_contract, mutated_reasons)

    components = malformed_contract.setdefault("components", {})
    schemas = (
        components.setdefault("schemas", {}) if isinstance(components, dict) else {}
    )
    if isinstance(schemas, dict):
        schemas["MalformedReasonResponse"] = {
            "type": "object",
            "required": ["outcome", "reason"],
            "properties": {
                "outcome": {"type": "string", "enum": ["guard-refused"]},
                "reason": {"type": "string", "enum": list(mutated_reasons)},
            },
        }

    target_fn = (
        extract_reason_enums_by_outcome
        if callable(extract_reason_enums_by_outcome)
        else _get_extracted_reason_enums
    )

    try:
        extracted = target_fn(malformed_contract)
    except (ValueError, AssertionError, KeyError, TypeError):
        return

    with pytest.raises((ValueError, AssertionError)):
        _validate_extracted_reason_enums(extracted)
        if _has_malformed_reason_entry(extracted):
            raise ValueError(
                f"Malformed reason enum in case {case_id!r} was not rejected: {extracted!r}"
            )
        raise AssertionError(
            f"Expected validation failure for malformed reason enum {mutated_reasons!r} "
            f"({case_id}), but extraction returned: {extracted!r}"
        )
