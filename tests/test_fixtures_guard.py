from __future__ import annotations
from conftest import load_json_fixture
import sys; from pathlib import Path; sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_scratch_quarantine"))

import json
from pathlib import Path
from typing import Any
import pytest

# Reuse your existing helper and fixture directory constants:
# from km_lexicon.tests.fixture_validator import validate_fixture_payload

from reference_python_validation_module import (
    FixtureValidationError,
    validate_fixture_payload,
)

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent

_CANDIDATE_FIXTURE_DIRS = (
    TESTS_DIR / "fixtures",
    ROOT_DIR / "fixtures",
)
FIXTURES_DIR = next(
    (path for path in _CANDIDATE_FIXTURE_DIRS if path.is_dir()),
    ROOT_DIR / "fixtures",
)

SHARED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))

@pytest.mark.parametrize("fixture_path", SHARED_FIXTURE_FILES)
def test_shared_fixture_matches_openapi_schema_v1(
    fixture_path: Path,
    openapi_contract: dict[str, Any],
) -> None:
    payload = load_json_fixture(fixture_path)
    errors: list[FixtureValidationError] = validate_fixture_payload(
        payload,
        fixture_path,
        openapi_contract,
    )
    assert not errors, (
        f"Fixture '{fixture_path.name}' failed validation with {len(errors)} error(s): "
        + "; ".join(str(err) for err in errors)
    )

def test_shared_fixtures_directory_is_not_empty() -> None:
    assert FIXTURES_DIR.is_dir(), f"Shared fixtures directory not found: {FIXTURES_DIR}"
    assert SHARED_FIXTURE_FILES, f"No shared JSON fixtures found in: {FIXTURES_DIR}"


#@pytest.fixture(scope="module")
#def openapi_contract() -> dict[str, Any]:
    #return {
        #"envelope_required": ["outcome", "reason"],
        #"blocks": {
            #"permitted": {"required": ["sanitized_query", "entries"]},
            #"guard-refused": {"required": []},
            #"rate-limited": {"required": []},
        #},
    #}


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
