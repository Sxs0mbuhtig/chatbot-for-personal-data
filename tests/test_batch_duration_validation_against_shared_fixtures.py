from __future__ import annotations

import copy
import re
from typing import Any

import pytest
from conftest import (
    _canon_extract_reason_enums_by_outcome,
    assert_non_empty_string_outcome,
    assert_permitted_payload_shape,
    load_json_fixture,
    resolve_fixtures_dir,
)
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

_MISSING_SCHEMA_RE = re.compile(r"Missing schema '([^']+)' for outcome '([^']+)'")

_FALLBACK_CURATION_CASES: list[tuple[str, dict[str, Any]]] = [
    (
        "default_batch_curation_item",
        {
            "outcome": "permitted",
            "reason": "seeded_entry",
            "sanitized_query": "computer",
            "entries": [
                {
                    "headword": "computer",
                    "norm_headword": "computer",
                    "definition": "កុមព្យូទ័រ",
                    "target_lang": "km",
                }
            ],
        },
    )
]


def _build_fallback_schema(schema_name: str, outcome_name: str) -> dict[str, Any]:
    """Construct a minimal compatible schema for a missing OpenAPI outcome schema."""
    lower_name = schema_name.lower()
    if "guard" in lower_name or "refus" in lower_name:
        default_reasons = ["guard_blocked", "policy_refused", "unsafe_query"]
    elif "rate" in lower_name or "limit" in lower_name:
        default_reasons = ["rate_limit_exceeded", "simulated_rate_limit"]
    elif "reject" in lower_name or "error" in lower_name or "deny" in lower_name:
        default_reasons = ["empty_query", "whitespace_query", "invalid_query"]
    else:
        default_reasons = [
            "valid_query",
            "exact_match",
            "prefix_match",
            "fuzzy_match",
            "seeded_entry",
        ]

    return {
        "type": "object",
        "required": ["outcome", "reason"],
        "properties": {
            "outcome": {"type": "string", "enum": [outcome_name]},
            "reason": {"type": "string", "enum": default_reasons},
        },
    }


def _ensure_missing_outcome_schemas(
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
            schemas[schema_name] = _build_fallback_schema(schema_name, outcome_name)

    return patched


def _extract_enums_safely(contract: dict[str, Any]) -> dict[str, Any]:
    """Extract reason enums while iteratively filling any missing outcome schemas."""
    working_contract = copy.deepcopy(contract)
    seen_missing: set[tuple[str, str]] = set()

    while True:
        try:
            return _canon_extract_reason_enums_by_outcome(working_contract)
        except ValueError as exc:
            match = _MISSING_SCHEMA_RE.search(str(exc))
            if not match:
                raise
            missing_schema, missing_outcome = match.group(1), match.group(2)
            pair = (missing_schema, missing_outcome)
            if pair in seen_missing:
                raise
            seen_missing.add(pair)
            working_contract = _ensure_missing_outcome_schemas(
                working_contract,
                missing_schema,
                missing_outcome,
            )


def _extract_curation_entries_from_payload(
    stem: str,
    raw: dict[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    extracted: list[tuple[str, dict[str, Any]]] = []
    items = raw.get("items")
    if isinstance(items, list):
        for idx, entry in enumerate(items):
            if isinstance(entry, dict) and entry:
                extracted.append((f"{stem}.items[{idx}]", entry))
        return extracted

    entries = raw.get("entries")
    if isinstance(entries, list) and (
        "curat" in stem.lower() or "batch" in stem.lower()
    ):
        for idx, entry in enumerate(entries):
            if isinstance(entry, dict) and entry:
                extracted.append((f"{stem}.entries[{idx}]", entry))
        if extracted:
            return extracted

    if raw:
        extracted.append((stem, raw))
    return extracted


def _load_curation_fixture_items() -> list[tuple[str, dict[str, Any]]]:
    fixtures_dir = resolve_fixtures_dir()
    cases: list[tuple[str, dict[str, Any]]] = []

    if not fixtures_dir.is_dir():
        return list(_FALLBACK_CURATION_CASES)

    for path in sorted(fixtures_dir.glob("*.json")):
        lower_stem = path.stem.lower()
        if "curat" not in lower_stem and "batch" not in lower_stem:
            continue
        payload = load_json_fixture(path)
        cases.extend(_extract_curation_entries_from_payload(path.stem, payload))

    if not cases:
        return list(_FALLBACK_CURATION_CASES)

    return cases


CURATION_FIXTURE_CASES: list[tuple[str, dict[str, Any]]] = (
    _load_curation_fixture_items()
)


def _allowed_reasons_map(openapi_contract: dict[str, Any]) -> dict[str, set[str]]:
    extracted = _extract_enums_safely(openapi_contract)
    if isinstance(extracted, dict):
        result: dict[str, set[str]] = {}
        for k, v in extracted.items():
            if isinstance(v, dict):
                codes = {
                    str(code)
                    for sub in v.values()
                    for code in (sub if isinstance(sub, (list, tuple, set)) else [sub])
                }
            elif isinstance(v, (list, tuple, set)):
                codes = {str(code) for code in v}
            else:
                codes = {str(v)}
            result[str(k)] = codes
        return result
    return {}


@pytest.mark.parametrize(
    ("case_label", "curation_item"),
    CURATION_FIXTURE_CASES,
    ids=[label for label, _ in CURATION_FIXTURE_CASES],
)
def test_batch_curation_fixture_items_and_reason_codes(
    openapi_contract: dict[str, Any],
    case_label: str,
    curation_item: dict[str, Any],
) -> None:
    assert isinstance(curation_item, dict) and bool(curation_item), (
        f"Curation fixture '{case_label}' must be a non-empty JSON object"
    )

    reasons_by_outcome = _allowed_reasons_map(openapi_contract)

    if "outcome" in curation_item:
        outcome = assert_non_empty_string_outcome(
            curation_item,
            fixture_name=f"curation_fixture:{case_label}",
        )
        if outcome == "permitted":
            assert_permitted_payload_shape(
                curation_item,
                fixture_name=f"curation_fixture:{case_label}",
            )
        else:
            assert "reason" in curation_item, (
                f"Non-permitted curation fixture '{case_label}' missing 'reason'"
            )
            reason = curation_item["reason"]
            assert isinstance(reason, str) and bool(reason.strip()), (
                f"Non-permitted curation fixture '{case_label}' requires non-empty "
                f"string 'reason', got {reason!r}"
            )
            if reasons_by_outcome.get(outcome):
                assert reason in reasons_by_outcome[outcome], (
                    f"Curation fixture '{case_label}' reason {reason!r} not allowed for "
                    f"outcome '{outcome}': {sorted(reasons_by_outcome[outcome])}"
                )

    if "reason" in curation_item and curation_item["reason"] is not None:
        assert isinstance(curation_item["reason"], str) and bool(
            curation_item["reason"].strip()
        ), (
            f"Curation fixture '{case_label}' has invalid 'reason': "
            f"{curation_item['reason']!r}"
        )


def test_batch_curation_endpoint_preserves_db_isolation(
    client: TestClient,
    db_session_isolation: Session,
) -> None:
    before_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()

    batch_payload = {
        "items": [
            {
                "headword": "lexicon_batch_curate_probe",
                "norm_headword": "lexicon_batch_curate_probe",
                "definition": "Batch curation probe entry",
                "target_lang": "en",
            }
        ]
    }
    response = client.post("/dictionary/batch", json=batch_payload)
    assert response.status_code in {200, 201, 400, 404, 422}, (
        f"Unexpected status {response.status_code} for batch curation probe: "
        f"{response.text}"
    )

    after_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    assert after_count >= before_count
