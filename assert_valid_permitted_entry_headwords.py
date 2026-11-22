from __future__ import annotations

from typing import Any

import pytest

BLANK_HEADWORDS: list[tuple[str, str]] = [
    ("empty", ""),
    ("spaces_only", "   "),
    ("tab_and_newline", " \t\n "),
]

DUPLICATE_HEADWORD_ENTRY_LISTS: list[tuple[str, list[dict[str, Any]]]] = [
    (
        "exact_duplicate",
        [
            {"headword": "កុមព្យូទ័រ", "cognates": []},
            {"headword": "កុមព្យូទ័រ", "cognates": []},
        ],
    ),
    (
        "whitespace_normalized_duplicate",
        [
            {"headword": "កុមព្យូទ័រ", "cognates": []},
            {"headword": " កុមព្យូទ័រ ", "cognates": []},
        ],
    ),
]


def assert_valid_permitted_entry_headwords(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    entries = payload.get("entries", [])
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
    ("blank_label", "blank_headword"),
    BLANK_HEADWORDS,
    ids=[label for label, _ in BLANK_HEADWORDS],
)
def test_blank_permitted_entry_headword_is_rejected(
    blank_label: str,
    blank_headword: str,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {"headword": blank_headword, "cognates": []},
        ],
    }

    with pytest.raises(
        AssertionError,
        match=r"\.headword must be a non-empty string",
    ):
        assert_valid_permitted_entry_headwords(
            payload,
            fixture_name=f"synthetic-blank-headword-{blank_label}.json",
        )


@pytest.mark.parametrize(
    ("dup_label", "entries"),
    DUPLICATE_HEADWORD_ENTRY_LISTS,
    ids=[label for label, _ in DUPLICATE_HEADWORD_ENTRY_LISTS],
)
def test_duplicate_permitted_entry_headword_is_rejected(
    dup_label: str,
    entries: list[dict[str, Any]],
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": entries,
    }

    with pytest.raises(
        AssertionError,
        match="duplicate headword",
    ):
        assert_valid_permitted_entry_headwords(
            payload,
            fixture_name=f"synthetic-duplicate-headword-{dup_label}.json",
        )
