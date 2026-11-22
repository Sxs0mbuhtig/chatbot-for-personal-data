from __future__ import annotations

import re
from pathlib import Path

import pytest

KEBAB_CASE_STEM_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

NON_KEBAB_CASE_FILENAMES: list[tuple[str, str]] = [
    ("snake_case", "permitted_cognates.json"),
    ("uppercase", "Permitted-Cognates.json"),
    ("camel_case", "guardRefusedInvalid.json"),
    ("pascal_case", "RateLimitedBurst.json"),
    ("spaces", "rate limited burst.json"),
    ("double_hyphen", "guard--refused.json"),
    ("leading_hyphen", "-permitted-cognates.json"),
    ("trailing_hyphen", "rate-limited-burst-.json"),
]


def assert_kebab_case_fixture_filename(fixture_path: Path) -> None:
    stem = fixture_path.stem
    assert KEBAB_CASE_STEM_PATTERN.fullmatch(stem) is not None, (
        f"Fixture filename '{fixture_path.name}' (stem '{stem}') must use "
        f"lowercase kebab-case matching ^[a-z0-9]+(?:-[a-z0-9]+)*$"
    )


@pytest.mark.parametrize(
    ("style_label", "bad_filename"),
    NON_KEBAB_CASE_FILENAMES,
    ids=[label for label, _ in NON_KEBAB_CASE_FILENAMES],
)
def test_non_kebab_case_fixture_filename_is_rejected(
    style_label: str,
    bad_filename: str,
) -> None:
    candidate_path = Path(bad_filename)

    with pytest.raises(
        AssertionError,
        match="must use lowercase kebab-case",
    ):
        assert_kebab_case_fixture_filename(candidate_path)
