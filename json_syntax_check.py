from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
ALL_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))


def parse_json_fixture(fixture_path: Path) -> Any:
    assert fixture_path.is_file(), f"Fixture path is not a regular file: {fixture_path}"
    raw_text = fixture_path.read_text(encoding="utf-8")
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"Invalid JSON syntax in '{fixture_path.name}' "
            f"at line {exc.lineno}, column {exc.colno}: {exc.msg}"
        ) from exc


@pytest.mark.parametrize(
    "fixture_path",
    ALL_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_fixture_file_parses_as_valid_json(fixture_path: Path) -> None:
    parsed = parse_json_fixture(fixture_path)
    assert parsed is not None or fixture_path.name.endswith(".json")
