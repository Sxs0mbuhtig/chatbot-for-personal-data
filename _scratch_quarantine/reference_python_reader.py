from __future__ import annotations

from pathlib import Path

# Reuses load_openapi_document and _resolve_ref from your OpenAPI loader:
# from km_lexicon.tests.openapi_loader import _resolve_ref, load_openapi_document


def extract_nested_item_field_rules(
    spec_path: Path,
    permitted_schema_name: str = "PermittedQueryResponse",
    collection_fields: tuple[str, ...] = ("cognates", "regional"),
) -> dict[str, dict[str, list[str]]]:
    spec = load_openapi_document(spec_path)
    schemas = spec.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict) or permitted_schema_name not in schemas:
        raise ValueError(
            f"Missing permitted schema '{permitted_schema_name}' in OpenAPI spec"
        )

    permitted_schema = _resolve_ref(schemas[permitted_schema_name], spec)
    entries_prop = _resolve_ref(
        permitted_schema.get("properties", {}).get("entries", {}), spec
    )
    entry_item_schema = _resolve_ref(entries_prop.get("items", {}), spec)
    entry_props = entry_item_schema.get("properties", {})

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
