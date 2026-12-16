from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class FixtureValidationError:
    fixture: Path
    outcome_block: str
    message: str


def detect_outcome_block(fixture_path: Path) -> str:
    stem = fixture_path.stem
    for prefix in ("permitted", "guard-refused", "rate-limited"):
        if stem == prefix or stem.startswith(f"{prefix}-"):
            return prefix
    raise ValueError(
        f"Unrecognized fixture outcome prefix in filename: {fixture_path.name}"
    )


def _validate_cognate_item(
    item: Any, index: int, fixture: Path, block: str
) -> list[FixtureValidationError]:
    errors: list[FixtureValidationError] = []
    if not isinstance(item, dict):
        return [
            FixtureValidationError(
                fixture, block, f"cognates[{index}] must be an object"
            )
        ]
    for required_key in ("language", "related_form", "note"):
        val = item.get(required_key)
        if not isinstance(val, str) or not val.strip():
            errors.append(
                FixtureValidationError(
                    fixture,
                    block,
                    f"cognates[{index}].{required_key} must be a non-empty string",
                )
            )
    return errors


def _validate_permitted_payload(
    payload: dict[str, Any], fixture: Path
) -> list[FixtureValidationError]:
    errors: list[FixtureValidationError] = []
    sanitized = payload.get("sanitized_query")
    if not isinstance(sanitized, str) or not sanitized.strip():
        errors.append(
            FixtureValidationError(
                fixture, "permitted", "sanitized_query must be a non-empty string"
            )
        )

    entries = payload.get("entries")
    if not isinstance(entries, list):
        errors.append(
            FixtureValidationError(fixture, "permitted", "entries must be a list")
        )
        return errors

    for entry_idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append(
                FixtureValidationError(
                    fixture, "permitted", f"entries[{entry_idx}] must be an object"
                )
            )
            continue
        for field_name in ("regional", "cognates"):
            if field_name not in entry:
                continue
            items = entry[field_name]
            if not isinstance(items, list):
                errors.append(
                    FixtureValidationError(
                        fixture,
                        "permitted",
                        f"entries[{entry_idx}].{field_name} must be a list",
                    )
                )
                continue
            for item_idx, item in enumerate(items):
                errors.extend(
                    _validate_cognate_item(
                        item, item_idx, fixture, f"permitted.{field_name}"
                    )
                )
    return errors


def validate_fixture_payload(
    payload: Any, fixture: Path, openapi_contract: dict[str, Any]
) -> list[FixtureValidationError]:
    block = detect_outcome_block(fixture)
    if not isinstance(payload, dict):
        return [
            FixtureValidationError(
                fixture, block, "Top-level fixture JSON must be an object"
            )
        ]

    envelope_fields: list[str] = openapi_contract.get(
        "envelope_required", ["outcome", "reason"]
    )
    block_spec: dict[str, Any] = openapi_contract.get("blocks", {}).get(block, {})
    required_fields: list[str] = block_spec.get("required", [])

    errors: list[FixtureValidationError] = []
    for key in envelope_fields + required_fields:
        if key not in payload:
            errors.append(
                FixtureValidationError(
                    fixture, block, f"Missing required field '{key}'"
                )
            )

    if payload.get("outcome") != block:
        errors.append(
            FixtureValidationError(
                fixture,
                block,
                f"Expected outcome '{block}', got {payload.get('outcome')!r}",
            )
        )

    if block == "permitted" and not errors:
        errors.extend(_validate_permitted_payload(payload, fixture))

    return errors


def validate_all_fixtures(
    fixtures_dir: Path, openapi_contract: dict[str, Any]
) -> list[FixtureValidationError]:
    all_errors: list[FixtureValidationError] = []
    for fixture_path in sorted(fixtures_dir.glob("*.json")):
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        all_errors.extend(
            validate_fixture_payload(payload, fixture_path, openapi_contract)
        )
    return all_errors
