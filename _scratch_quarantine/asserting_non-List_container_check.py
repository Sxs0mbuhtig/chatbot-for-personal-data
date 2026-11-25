from __future__ import annotations

import re
from typing import Any

import pytest

COGNATE_CONTAINER_KEYS: tuple[str, str] = ("cognates", "regional_cognates")
NON_LIST_CONTAINERS: list[tuple[str, Any]] = [
    ("str", "Thai"),
    ("int", 1),
    ("float", 1.5),
    ("bool", False),
    ("dict", {"language": "Thai", "related_form": "คอมพิวเตอร์", "note": "loanword"}),
]
NON_LIST_COGNATE_CASES: list[tuple[str, str, Any]] = [
    (f"{container_key}_{type_label}", container_key, bad_value)
    for container_key in COGNATE_CONTAINER_KEYS
    for type_label, bad_value in NON_LIST_CONTAINERS
]


def _extract_cognate_items(
    entry: dict[str, Any],
    fixture_name: str,
    entry_index: int,
) -> list[Any]:
    for key in COGNATE_CONTAINER_KEYS:
        if key in entry and entry[key] is not None:
            items = entry[key]
            assert isinstance(items, list), (
                f"Permitted fixture '{fixture_name}' entries[{entry_index}].{key} "
                f"must be a list, got {type(items).__name__}"
            )
            return items
    return []


def assert_permitted_cognates_have_non_empty_fields(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    entries = payload.get("entries", [])
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' field 'entries' must be a list, "
        f"got {type(entries).__name__}"
    )

    for entry_index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entries[{entry_index}] must be an object, "
            f"got {type(entry).__name__}"
        )
        _extract_cognate_items(entry, fixture_name, entry_index)


@pytest.mark.parametrize(
    ("case_label", "container_key", "bad_container"),
    NON_LIST_COGNATE_CASES,
    ids=[label for label, _, _ in NON_LIST_COGNATE_CASES],
)
def test_non_list_cognates_or_regional_cognates_is_rejected(
    case_label: str,
    container_key: str,
    bad_container: Any,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {
                "headword": "កុមព្យូទ័រ",
                container_key: bad_container,
            }
        ],
    }

    with pytest.raises(
        AssertionError,
        match=rf"entries\[0\]\.{re.escape(container_key)} must be a list",
    ):
        assert_permitted_cognates_have_non_empty_fields(
            payload,
            fixture_name=f"synthetic-cognate-container-{case_label}.json",
        )
