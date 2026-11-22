from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
REQUIRED_OUTCOMES: tuple[str, str, str] = (
    "permitted",
    "guard-refused",
    "rate-limited",
)


def find_fixtures_for_outcome(fixtures_dir: Path, outcome: str) -> list[Path]:
    return [
        path
        for path in sorted(fixtures_dir.glob("*.json"))
        if path.stem == outcome or path.stem.startswith(f"{outcome}-")
    ]


@pytest.mark.parametrize(
    "outcome",
    REQUIRED_OUTCOMES,
    ids=REQUIRED_OUTCOMES,
)
def test_required_outcome_fixture_files_exist(outcome: str) -> None:
    assert FIXTURES_DIR.is_dir(), f"Fixtures directory does not exist: {FIXTURES_DIR}"

    matching_fixtures = find_fixtures_for_outcome(FIXTURES_DIR, outcome)
    assert matching_fixtures, (
        f"Expected at least one '{outcome}' fixture JSON file in '{FIXTURES_DIR}', "
        f"found none"
    )
