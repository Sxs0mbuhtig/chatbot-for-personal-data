from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
PERMITTED_FIXTURE_FILES = sorted(FIXTURES_DIR.glob("permitted*.json"))
REQUIRED_COGNATE_FIELDS = ("language", "related_form", "note")


def _extract_cognate_items(
    entry: dict[str, Any], fixture_name: str, entry_index: int
) -> list[Any]:
    for key in ("cognates", "regional_cognates"):
        if key in entry and entry[key] is not None:
            items = entry[key]
            assert isinstance(items, list), (
                f"Permitted fixture '{fixture_name}' entry[{entry_index}].{key} "
                f"must be a list, got {type(items).__name__}"
            )
            return items
    return []


def assert_cognate_fields_on_permitted_payload(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    entries = payload.get("entries", [])
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' field 'entries' must be a list"
    )

    for entry_index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entries[{entry_index}] must be an object"
        )
        cognate_items = _extract_cognate_items(entry, fixture_name, entry_index)

        for cognate_index, cognate in enumerate(cognate_items):
            assert isinstance(cognate, dict), (
                f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                f"cognate[{cognate_index}] must be an object"
            )
            for field in REQUIRED_COGNATE_FIELDS:
                assert field in cognate, (
                    f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                    f"cognate[{cognate_index}] missing required '{field}' field"
                )
                value = cognate[field]
                assert isinstance(value, str) and bool(value.strip()), (
                    f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                    f"cognate[{cognate_index}].{field} must be a non-empty string, "
                    f"got {value!r}"
                )


@pytest.mark.parametrize(
    "fixture_path",
    PERMITTED_FIXTURE_FILES,
    ids=lambda path: path.name,
)
def test_permitted_fixture_entries_have_required_cognate_fields(
    fixture_path: Path,
) -> None:
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Permitted fixture '{fixture_path.name}' must contain a top-level JSON object"
    )
    assert_cognate_fields_on_permitted_payload(payload, fixture_path.name)
