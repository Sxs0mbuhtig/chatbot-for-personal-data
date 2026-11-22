from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
ALL_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("*.json"))


def assert_non_empty_string_reason(
    payload: dict[str, Any],
    fixture_name: str,
) -> str:
    assert "reason" in payload, (
        f"Fixture '{fixture_name}' missing required 'reason' field"
    )
    reason = payload["reason"]
    assert isinstance(reason, str), (
        f"Fixture '{fixture_name}' field 'reason' must be a string, "
        f"got {type(reason).__name__}"
    )
    assert bool(reason.strip()), (
        f"Fixture '{fixture_name}' field 'reason' must be a non-empty string, "
        f"got {reason!r}"
    )
    return reason


@pytest.mark.parametrize(
    "fixture_path",
    ALL_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_shared_fixture_includes_non_empty_string_reason(
    fixture_path: Path,
) -> None:
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Fixture '{fixture_path.name}' must decode to a top-level JSON object"
    )
    assert_non_empty_string_reason(payload, fixture_name=fixture_path.name)
