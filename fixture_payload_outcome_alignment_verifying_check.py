from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SHARED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))
OUTCOME_PREFIXES = ("permitted", "guard-refused", "rate-limited")


def extract_expected_outcome(fixture_path: Path) -> str:
    stem = fixture_path.stem
    for prefix in OUTCOME_PREFIXES:
        if stem == prefix or stem.startswith(f"{prefix}-"):
            return prefix
    raise ValueError(
        f"Fixture filename '{fixture_path.name}' must start with one of {OUTCOME_PREFIXES}"
    )


@pytest.mark.parametrize(
    "fixture_path",
    SHARED_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_fixture_outcome_matches_filename_prefix(fixture_path: Path) -> None:
    expected_outcome = extract_expected_outcome(fixture_path)
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))

    assert isinstance(payload, dict), (
        f"Fixture '{fixture_path.name}' must contain a top-level JSON object"
    )
    actual_outcome = payload.get("outcome")
    assert actual_outcome == expected_outcome, (
        f"Fixture '{fixture_path.name}' has outcome {actual_outcome!r}, "
        f"expected {expected_outcome!r} from filename prefix"
    )
