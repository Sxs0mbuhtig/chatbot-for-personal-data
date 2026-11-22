from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml


def load_openapi_document(spec_path: Path) -> dict[str, Any]:
    raw_text = spec_path.read_text(encoding="utf-8")
    if spec_path.suffix.lower() == ".json":
        data = json.loads(raw_text)
    else:
        data = yaml.safe_load(raw_text)
    if not isinstance(data, dict):
        raise ValueError(f"OpenAPI document must be a mapping: {spec_path}")
    return data


def _resolve_ref(node: Any, root: dict[str, Any], seen: set[str] | None = None) -> Any:
    if not isinstance(node, dict) or "$ref" not in node:
        return node
    ref = node["$ref"]
    if not isinstance(ref, str) or not ref.startswith("#/"):
        raise ValueError(f"Unsupported $ref target: {ref!r}")
    visited = set(seen or ())
    if ref in visited:
        raise ValueError(f"Cyclic $ref detected: {ref}")
    visited.add(ref)

    target: Any = root
    for part in ref[2:].split("/"):
        unescaped = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, dict) or unescaped not in target:
            raise KeyError(f"Unresolved $ref path '{ref}' at segment '{unescaped}'")
        target = target[unescaped]
    return _resolve_ref(target, root, visited)


def load_openapi_contract_blocks(
    spec_path: Path,
    envelope_schema_name: str = "QueryResponseEnvelope",
    outcome_schema_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    spec = load_openapi_document(spec_path)
    schemas = spec.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        raise ValueError("OpenAPI spec missing components.schemas mapping")

    mapping = outcome_schema_map or {
        "permitted": "PermittedQueryResponse",
        "guard-refused": "GuardRefusedQueryResponse",
        "rate-limited": "RateLimitedQueryResponse",
    }

    envelope_schema = _resolve_ref(schemas.get(envelope_schema_name, {}), spec)
    envelope_required = list(envelope_schema.get("required", ["outcome", "reason"]))

    blocks: dict[str, Any] = {}
    for outcome_key, schema_name in mapping.items():
        outcome_schema = _resolve_ref(schemas.get(schema_name, {}), spec)
        required_fields = list(outcome_schema.get("required", []))
        blocks[outcome_key] = {"required": required_fields}

    return {
        "envelope_required": envelope_required,
        "blocks": blocks,
    }
