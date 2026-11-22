from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
PERMITTED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("permitted*.json"))


def assert_valid_permitted_entry_headwords(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    assert "entries" in payload, (
        f"Permitted fixture '{fixture_name}' missing required 'entries' field"
    )
    entries = payload["entries"]
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' field 'entries' must be a list, "
        f"got {type(entries).__name__}"
    )

    seen_headwords: set[str] = set()
    for index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entries[{index}] must be an object, "
            f"got {type(entry).__name__}"
        )
        assert "headword" in entry, (
            f"Permitted fixture '{fixture_name}' entries[{index}] missing required 'headword' field"
        )
        headword = entry["headword"]
        assert isinstance(headword, str) and bool(headword.strip()), (
            f"Permitted fixture '{fixture_name}' entries[{index}].headword must be a "
            f"non-empty string, got {headword!r}"
        )

        normalized_headword = headword.strip()
        assert normalized_headword not in seen_headwords, (
            f"Permitted fixture '{fixture_name}' has duplicate headword "
            f"{normalized_headword!r} at entries[{index}]"
        )
        seen_headwords.add(normalized_headword)


@pytest.mark.parametrize(
    "fixture_path",
    PERMITTED_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_permitted_fixture_entries_have_non_blank_unique_headwords(
    fixture_path: Path,
) -> None:
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Permitted fixture '{fixture_path.name}' must decode to a top-level JSON object"
    )
    assert_valid_permitted_entry_headwords(payload, fixture_name=fixture_path.name)
