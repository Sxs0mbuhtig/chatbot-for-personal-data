from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _collect_fixture_entries(fixtures_dir: Path) -> list[Path]:
    if not fixtures_dir.is_dir():
        return []
    return sorted(fixtures_dir.iterdir())


def assert_lowercase_json_extension(entry_path: Path) -> None:
    assert entry_path.is_file(), (
        f"Expected '{entry_path.name}' in '{entry_path.parent}' to be a regular file"
    )
    assert entry_path.suffix == ".json", (
        f"Fixture file '{entry_path.name}' must use a lowercase '.json' extension, "
        f"got suffix {entry_path.suffix!r}"
    )


@pytest.mark.parametrize(
    "entry_path",
    _collect_fixture_entries(FIXTURES_DIR),
    ids=lambda path: path.name,
)
def test_fixture_file_uses_lowercase_json_extension(entry_path: Path) -> None:
    assert FIXTURES_DIR.is_dir(), f"Fixtures directory does not exist: {FIXTURES_DIR}"
    assert_lowercase_json_extension(entry_path)
