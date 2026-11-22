from __future__ import annotations

import re
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
ALL_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))
KEBAB_CASE_STEM_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def assert_kebab_case_fixture_filename(fixture_path: Path) -> None:
    stem = fixture_path.stem
    assert KEBAB_CASE_STEM_PATTERN.fullmatch(stem) is not None, (
        f"Fixture filename '{fixture_path.name}' (stem '{stem}') must use "
        f"lowercase kebab-case matching ^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )


@pytest.mark.parametrize(
    "fixture_path",
    ALL_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_fixture_filename_uses_lowercase_kebab_case(fixture_path: Path) -> None:
    assert_kebab_case_fixture_filename(fixture_path)
