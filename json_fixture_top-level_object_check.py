from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
ALL_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))


def assert_top_level_json_object(payload: Any, fixture_name: str) -> dict[str, Any]:
    assert isinstance(payload, dict), (
        f"Fixture '{fixture_name}' must decode to a top-level JSON object, "
        f"got {type(payload).__name__}"
    )
    return payload


@pytest.mark.parametrize(
    "fixture_path",
    ALL_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_fixture_decodes_to_top_level_json_object(fixture_path: Path) -> None:
    raw_text = fixture_path.read_text(encoding="utf-8")
    decoded = json.loads(raw_text)
    assert_top_level_json_object(decoded, fixture_name=fixture_path.name)
