from __future__ import annotations

from typing import Any

import pytest

MISSING_HEADWORD_INDEX_CASES: list[tuple[str, int]] = [
    ("first_entry", 0),
    ("second_entry", 1),
]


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
    ("position_label", "missing_index"),
    MISSING_HEADWORD_INDEX_CASES,
    ids=[label for label, _ in MISSING_HEADWORD_INDEX_CASES],
)
def test_permitted_entry_missing_headword_is_rejected(
    position_label: str,
    missing_index: int,
) -> None:
    entry_without_headword: dict[str, Any] = {"cognates": []}
    entries: list[dict[str, Any]] = [
        {"headword": f"entry-{i}", "cognates": []}
        for i in range(missing_index)
    ] + [entry_without_headword]

    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": entries,
    }

    with pytest.raises(
        AssertionError,
        match=rf"entries\[{missing_index}\] missing required 'headword' field",
    ):
        assert_valid_permitted_entry_headwords(
            payload,
            fixture_name=f"synthetic-missing-headword-{position_label}.json",
        )
