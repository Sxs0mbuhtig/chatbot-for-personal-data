from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SHARED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))


def load_openapi_document(spec_path: Path) -> dict[str, Any]:
    if isinstance(spec_path, dict):
        return spec_path
    raw_text = spec_path.read_text(encoding="utf-8")
    if spec_path.suffix.lower() == ".json":
        data = json.loads(raw_text)
    else:
        data = yaml.safe_load(raw_text)
    if not isinstance(data, dict):
        raise TypeError(f"OpenAPI document must be a mapping: {spec_path}")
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


def extract_reason_enums_by_outcome(
    spec_path: Path,
    envelope_schema_name: str = "QueryResponseEnvelope",
    outcome_schema_map: dict[str, str] | None = None,
) -> dict[str, list[str]]:
    spec = load_openapi_document(spec_path)
    schemas = spec.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        raise TypeError("OpenAPI spec missing components.schemas mapping")

    mapping = outcome_schema_map or {
        "permitted": "SearchResponse",
        "guard-refused": "GuardRefusedQueryResponse",
        "rate-limited": "RateLimitedQueryResponse",
    }

    envelope_schema = _resolve_ref(schemas.get(envelope_schema_name, {}), spec)
    envelope_reason = _resolve_ref(
        envelope_schema.get("properties", {}).get("reason", {}), spec
    )
    fallback_reasons = (
        list(envelope_reason.get("enum", []))
        if isinstance(envelope_reason, dict)
        else []
    )

    reasons_by_outcome: dict[str, list[str]] = {}
    for outcome_key, schema_name in mapping.items():
        if schema_name not in schemas:
            raise ValueError(
                f"Missing schema '{schema_name}' for outcome '{outcome_key}'"
            )
        outcome_schema = _resolve_ref(schemas[schema_name], spec)
        props = outcome_schema.get("properties", {})
        reason_prop = (
            _resolve_ref(props.get("reason", {}), spec)
            if isinstance(props, dict)
            else {}
        )

        enum_values = reason_prop.get("enum") if isinstance(reason_prop, dict) else None
        if isinstance(enum_values, list):
            reasons_by_outcome[outcome_key] = list(enum_values)
        else:
            reasons_by_outcome[outcome_key] = list(fallback_reasons)

    return reasons_by_outcome


def detect_outcome_prefix(fixture_path: Path) -> str:
    stem = fixture_path.stem
    for prefix in ("permitted", "guard-refused", "rate-limited"):
        if stem == prefix or stem.startswith(f"{prefix}-"):
            return prefix
    raise ValueError(
        f"Unrecognized fixture outcome prefix in filename: {fixture_path.name}"
    )


@pytest.fixture(scope="module")
def reasons_by_outcome(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, list[str]]:
    spec_file = tmp_path_factory.mktemp("spec") / "openapi.json"
    spec_file.write_text(
        """
        {
          "openapi": "3.1.0",
          "components": {
            "schemas": {
              "QueryResponseEnvelope": {
                "type": "object",
                "required": ["outcome", "reason"],
                "properties": {
                  "outcome": {"type": "string"},
                  "reason": {"type": "string"}
                }
              },
              "SearchResponse": {
                "type": "object",
                "properties": {
                  "reason": {
                    "type": "string",
                    "enum": ["query_permitted"]
                  }
                }
              },
              "GuardRefusedQueryResponse": {
                "type": "object",
                "properties": {
                  "reason": {
                    "type": "string",
                    "enum": ["guard_rejected_query", "upstream_gateway_unavailable"]
                  }
                }
              },
              "RateLimitedQueryResponse": {
                "type": "object",
                "properties": {
                  "reason": {
                    "type": "string",
                    "enum": ["rate_limit_exceeded"]
                  }
                }
              }
            }
          }
        }
        """.strip(),
        encoding="utf-8",
    )
    return extract_reason_enums_by_outcome(spec_file)


@pytest.mark.parametrize(
    "fixture_path",
    SHARED_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_fixture_reason_belongs_to_outcome_enum(
    fixture_path: Path,
    reasons_by_outcome: dict[str, list[str]],
) -> None:
    outcome = detect_outcome_prefix(fixture_path)
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Fixture {fixture_path.name} must contain a JSON object"
    )

    reason = payload.get("reason")
    assert isinstance(reason, str) and reason.strip(), (
        f"Fixture {fixture_path.name} missing non-empty string 'reason'"
    )

    allowed_reasons = reasons_by_outcome.get(outcome, [])
    assert reason in allowed_reasons, (
        f"Fixture {fixture_path.name} ({outcome}) has reason {reason!r} not in allowed enum: {allowed_reasons}"
    )
