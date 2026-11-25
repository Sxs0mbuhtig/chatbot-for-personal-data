from __future__ import annotations

from typing import Any

import pytest

NON_STRING_HEADWORDS: list[tuple[str, Any]] = [
    ("none", None),
    ("int", 101),
    ("float", 2.5),
    ("bool", True),
    ("list", ["កុមព្យូទ័រ"]),
    ("dict", {"term": "កុមព្យូទ័រ"}),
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
    ("type_label", "bad_headword"),
    NON_STRING_HEADWORDS,
    ids=[label for label, _ in NON_STRING_HEADWORDS],
)
def test_non_string_permitted_entry_headword_is_rejected(
    type_label: str,
    bad_headword: Any,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {"headword": bad_headword, "cognates": []},
        ],
    }

    with pytest.raises(
        AssertionError,
        match=r"entries\[0\]\.headword must be a non-empty string",
    ):
        assert_valid_permitted_entry_headwords(
            payload,
            fixture_name=f"synthetic-headword-type-{type_label}.json",
        )
