from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

# Import from your fixture validation helper module:
# from km_lexicon.tests.fixture_validator import validate_fixture_payload

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SHARED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))


@pytest.fixture(scope="module")
def openapi_contract() -> dict[str, Any]:
    return {
        "envelope_required": ["outcome", "reason"],
        "blocks": {
            "permitted": {"required": ["sanitized_query", "entries"]},
            "guard-refused": {"required": []},
            "rate-limited": {"required": []},
        },
    }


@pytest.mark.parametrize(
    "fixture_path",
    SHARED_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_shared_fixture_matches_openapi_schema(
    fixture_path: Path,
    openapi_contract: dict[str, Any],
) -> None:
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    errors = validate_fixture_payload(payload, fixture_path, openapi_contract)

    assert not errors, "\n".join(
        f"[{err.outcome_block}] {err.fixture.name}: {err.message}" for err in errors
    )
