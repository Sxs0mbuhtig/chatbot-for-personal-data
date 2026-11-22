from __future__ import annotations

from typing import Any

import pytest

NON_OBJECT_ENTRY_ITEMS: list[tuple[str, Any]] = [
    ("none", None),
    ("str", "កុមព្យូទ័រ"),
    ("int", 42),
    ("float", 3.14),
    ("bool", True),
    ("list", ["កុមព្យូទ័រ", "Thai"]),
]


def assert_permitted_payload_shape(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    assert "sanitized_query" in payload, (
        f"Permitted fixture '{fixture_name}' missing required 'sanitized_query' field"
    )
    sanitized_query = payload["sanitized_query"]
    assert isinstance(sanitized_query, str) and bool(sanitized_query.strip()), (
        f"Permitted fixture '{fixture_name}' must have a non-empty string 'sanitized_query', "
        f"got {sanitized_query!r}"
    )

    assert "entries" in payload, (
        f"Permitted fixture '{fixture_name}' missing required 'entries' field"
    )
    entries = payload["entries"]
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' must have a list 'entries', "
        f"got {type(entries).__name__}"
    )
    for index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entries[{index}] must be an object, "
            f"got {type(entry).__name__}"
        )


@pytest.mark.parametrize(
    ("item_label", "bad_entry"),
    NON_OBJECT_ENTRY_ITEMS,
    ids=[label for label, _ in NON_OBJECT_ENTRY_ITEMS],
)
def test_non_object_item_inside_permitted_entries_is_rejected(
    item_label: str,
    bad_entry: Any,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [bad_entry],
    }

    with pytest.raises(
        AssertionError,
        match=r"entries\[0\] must be an object",
    ):
        assert_permitted_payload_shape(
            payload,
            fixture_name=f"synthetic-entry-item-{item_label}.json",
        )
