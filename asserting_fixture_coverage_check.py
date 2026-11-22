from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
COGNATE_CONTAINER_KEYS: tuple[str, str] = ("cognates", "regional_cognates")


def count_permitted_fixture_cognates(fixtures_dir: Path) -> int:
    assert fixtures_dir.is_dir(), f"Fixtures directory does not exist: {fixtures_dir}"

    permitted_files = sorted(fixtures_dir.glob("permitted*.json"))
    assert permitted_files, f"No 'permitted*.json' fixtures found in {fixtures_dir}"

    cognate_count = 0
    for fixture_path in permitted_files:
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        assert isinstance(payload, dict), (
            f"Permitted fixture '{fixture_path.name}' must decode to a top-level JSON object"
        )

        entries = payload.get("entries", [])
        assert isinstance(entries, list), (
            f"Permitted fixture '{fixture_path.name}' field 'entries' must be a list"
        )

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for key in COGNATE_CONTAINER_KEYS:
                items = entry.get(key)
                if isinstance(items, list):
                    cognate_count += sum(1 for item in items if isinstance(item, dict))

    return cognate_count


def test_at_least_one_permitted_fixture_has_non_empty_cognates() -> None:
    cognate_count = count_permitted_fixture_cognates(FIXTURES_DIR)
    assert cognate_count >= 1, (
        f"Expected at least one permitted fixture in '{FIXTURES_DIR}' to contain "
        f"non-empty cognate items, found {cognate_count}"
    )
