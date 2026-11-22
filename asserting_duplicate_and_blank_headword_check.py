from __future__ import annotations

from typing import Any

import pytest

INVALID_HEADWORD_VALUE_CASES: list[tuple[str, list[dict[str, Any]], str]] = [
    (
        "empty_string",
        [{"headword": "", "cognates": []}],
        r"entries\[0\]\.headword must be a non-empty string",
    ),
    (
        "spaces_only",
        [{"headword": "   ", "cognates": []}],
        r"entries\[0\]\.headword must be a non-empty string",
    ),
    (
        "tab_and_newline",
        [{"headword": " \t\n ", "cognates": []}],
        r"entries\[0\]\.headword must be a non-empty string",
    ),
    (
        "exact_duplicate",
        [
            {"headword": "កុមព្យូទ័រ", "cognates": []},
            {"headword": "កុមព្យូទ័រ", "cognates": []},
        ],
        r"has duplicate headword 'កុមព្យូទ័រ' at entries\[1\]",
    ),
    (
        "padded_duplicate",
        [
            {"headword": "កុមព្យូទ័រ", "cognates": []},
            {"headword": "  កុមព្យូទ័រ \n", "cognates": []},
        ],
        r"has duplicate headword 'កុមព្យូទ័រ' at entries\[1\]",
    ),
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
    ("case_label", "entries", "expected_pattern"),
    INVALID_HEADWORD_VALUE_CASES,
    ids=[label for label, _, _ in INVALID_HEADWORD_VALUE_CASES],
)
def test_duplicate_or_blank_permitted_entry_headword_is_rejected(
    case_label: str,
    entries: list[dict[str, Any]],
    expected_pattern: str,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": entries,
    }

    with pytest.raises(AssertionError, match=expected_pattern):
        assert_valid_permitted_entry_headwords(
            payload,
            fixture_name=f"synthetic-headword-{case_label}.json",
        )
