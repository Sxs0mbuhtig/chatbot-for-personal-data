from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
PERMITTED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("permitted*.json"))


def assert_permitted_payload_shape(payload: dict[str, Any], fixture_name: str) -> None:
    assert "sanitized_query" in payload, (
        f"Permitted fixture '{fixture_name}' missing required 'sanitized_query' field"
    )
    sanitized_query = payload["sanitized_query"]
    assert isinstance(sanitized_query, str) and bool(sanitized_query.strip()), (
        f"Permitted fixture '{fixture_name}' must have a non-empty string 'sanitized_query', "
        f"got {sanitized_query!r}"
    )

    assert "entries" in payload, (
        f"Permitted fixture '{fixture_name}' missing required 'entries' field"
    )
    entries = payload["entries"]
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' must have a list 'entries', "
        f"got {type(entries).__name__}"
    )
    for index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entry[{index}] must be an object, "
            f"got {type(entry).__name__}"
        )


@pytest.mark.parametrize(
    "fixture_path",
    PERMITTED_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_permitted_fixture_includes_sanitized_query_and_entries(
    fixture_path: Path,
) -> None:
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Permitted fixture '{fixture_path.name}' must contain a top-level JSON object"
    )
    assert_permitted_payload_shape(payload, fixture_path.name)
