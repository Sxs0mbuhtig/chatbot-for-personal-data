from __future__ import annotations

from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SHARED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))
REQUIRED_OUTCOMES = {"permitted", "guard-refused", "rate-limited"}


def detect_outcome_block(fixture_path: Path) -> str:
    stem = fixture_path.stem
    for prefix in ("permitted", "guard-refused", "rate-limited"):
        if stem == prefix or stem.startswith(f"{prefix}-"):
            return prefix
    raise ValueError(
        f"Unrecognized fixture outcome prefix in filename: {fixture_path.name}"
    )


def test_shared_fixtures_cover_all_outcomes() -> None:
    present_outcomes = {detect_outcome_block(path) for path in SHARED_FIXTURE_FILES}
    missing_outcomes = sorted(REQUIRED_OUTCOMES - present_outcomes)

    assert not missing_outcomes, (
        f"Missing shared fixtures for outcome(s): {', '.join(missing_outcomes)} "
        f"in {FIXTURES_DIR} (found: {[p.name for p in SHARED_FIXTURE_FILES]})"
    )
