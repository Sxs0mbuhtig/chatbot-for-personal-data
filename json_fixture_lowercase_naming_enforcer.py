from __future__ import annotations

from pathlib import Path

import pytest

INVALID_EXTENSION_FILENAMES: list[tuple[str, str]] = [
    ("upper_json", "permitted-cognates.JSON"),
    ("mixed_title_json", "guard-refused-invalid.Json"),
    ("mixed_case_json", "rate-limited-burst.jSoN"),
    ("yaml_ext", "permitted-cognates.yaml"),
    ("yml_ext", "guard-refused-invalid.yml"),
    ("txt_ext", "rate-limited-burst.txt"),
    ("md_ext", "README.md"),
    ("bak_ext", "permitted-cognates.bak"),
    ("no_ext", "extensionless-fixture"),
]


def assert_lowercase_json_extension(entry_path: Path) -> None:
    assert entry_path.is_file(), (
        f"Expected '{entry_path.name}' in '{entry_path.parent}' to be a regular file"
    )
    assert entry_path.suffix == ".json", (
        f"Fixture file '{entry_path.name}' must use a lowercase '.json' extension, "
        f"got suffix {entry_path.suffix!r}"
    )


@pytest.mark.parametrize(
    ("ext_label", "filename"),
    INVALID_EXTENSION_FILENAMES,
    ids=[label for label, _ in INVALID_EXTENSION_FILENAMES],
)
def test_uppercase_or_non_json_extension_is_rejected(
    tmp_path: Path,
    ext_label: str,
    filename: str,
) -> None:
    candidate_file = tmp_path / filename
    candidate_file.write_text("{}", encoding="utf-8")

    with pytest.raises(
        AssertionError,
        match=r"must use a lowercase '\.json' extension",
    ):
        assert_lowercase_json_extension(candidate_file)
