from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def find_case_colliding_fixtures(fixtures_dir: Path) -> dict[str, list[str]]:
    assert fixtures_dir.is_dir(), f"Fixtures directory does not exist: {fixtures_dir}"

    grouped_by_folded_name: dict[str, list[str]] = defaultdict(list)
    for fixture_path in sorted(fixtures_dir.glob("*.json")):
        folded_key = fixture_path.name.casefold()
        grouped_by_folded_name[folded_key].append(fixture_path.name)

    return {
        folded_name: names
        for folded_name, names in grouped_by_folded_name.items()
        if len(names) > 1
    }


def test_fixtures_dir_has_unique_filenames_without_case_collisions() -> None:
    collisions = find_case_colliding_fixtures(FIXTURES_DIR)
    assert not collisions, (
        f"Duplicate or case-colliding JSON fixture filenames found in '{FIXTURES_DIR}': "
        f"{collisions}"
    )
