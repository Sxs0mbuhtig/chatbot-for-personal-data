from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from extract_reason_enums_by_outcome import _resolve_ref, load_openapi_document


def extract_nested_item_field_rules(
    spec_path: Path,
    collection_fields: tuple[str, ...] = ("cognates",),
) -> dict[str, dict[str, list[str]]]:
    spec = load_openapi_document(spec_path)
    schemas = spec.get("components", {}).get("schemas", {})
    entry_schema = _resolve_ref(schemas.get("LexiconEntry", {}), spec)
    entry_props = (
        entry_schema.get("properties", {}) if isinstance(entry_schema, dict) else {}
    )

    rules: dict[str, dict[str, list[str]]] = {}
    for field_name in collection_fields:
        if field_name not in entry_props:
            continue
        coll_schema = _resolve_ref(entry_props[field_name], spec)
        item_schema = _resolve_ref(coll_schema.get("items", {}), spec)
        item_props = item_schema.get("properties", {})

        required_fields = list(item_schema.get("required", []))
        defined_fields = list(item_props.keys()) if isinstance(item_props, dict) else []
        rules[field_name] = {
            "required": required_fields,
            "properties": defined_fields,
        }

    return rules


def validate_cognate_collection_against_rules(
    cognates: Any,
    required_fields: list[str],
    entry_index: int = 0,
) -> list[str]:
    if not isinstance(cognates, list):
        return [f"entries[{entry_index}].cognates must be a list"]

    errors: list[str] = []
    for item_idx, item in enumerate(cognates):
        if not isinstance(item, dict):
            errors.append(
                f"entries[{entry_index}].cognates[{item_idx}] must be an object"
            )
            continue
        for req_field in required_fields:
            value = item.get(req_field)
            if not isinstance(value, str) or not value.strip():
                errors.append(
                    f"entries[{entry_index}].cognates[{item_idx}].{req_field} must be a non-empty string"
                )
    return errors


@pytest.fixture(scope="module")
def cognate_required_fields(tmp_path_factory: pytest.TempPathFactory) -> list[str]:
    spec_file = tmp_path_factory.mktemp("spec") / "openapi.json"
    spec_file.write_text(
        """
        {
          "openapi": "3.1.0",
          "components": {
            "schemas": {
              "CognateItem": {
                "type": "object",
                "required": ["language", "related_form", "note"],
                "properties": {
                  "language": {"type": "string"},
                  "related_form": {"type": "string"},
                  "note": {"type": "string"}
                }
              },
              "LexiconEntry": {
                "type": "object",
                "properties": {
                  "headword": {"type": "string"},
                  "cognates": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/CognateItem"}
                  }
                }
              },
              "PermittedQueryResponse": {
                "type": "object",
                "required": ["sanitized_query", "entries"],
                "properties": {
                  "sanitized_query": {"type": "string"},
                  "entries": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/LexiconEntry"}
                  }
                }
              }
            }
          }
        }
        """.strip(),
        encoding="utf-8",
    )
    rules = extract_nested_item_field_rules(spec_file, collection_fields=("cognates",))
    return rules["cognates"]["required"]


@pytest.mark.parametrize(
    "missing_field",
    ["language", "related_form", "note"],
)
def test_missing_required_cognate_field_is_rejected(
    cognate_required_fields: list[str],
    missing_field: str,
) -> None:
    assert missing_field in cognate_required_fields, (
        f"Expected '{missing_field}' to be declared in OpenAPI required cognate fields: {cognate_required_fields}"
    )

    incomplete_cognate = {
        "language": "th",
        "related_form": "คอมพิวเตอร์",
        "note": "Modern technical loanword cognate",
    }
    incomplete_cognate.pop(missing_field)

    response_payload = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {
                "headword": "កុមព្យូទ័រ",
                "cognates": [incomplete_cognate],
            }
        ],
    }

    errors = validate_cognate_collection_against_rules(
        response_payload["entries"][0]["cognates"],
        cognate_required_fields,
    )

    assert errors, (
        f"Expected validation error when '{missing_field}' is missing from cognate item"
    )
    assert any(missing_field in err for err in errors), (
        f"Expected error message to mention '{missing_field}', got: {errors}"
    )
