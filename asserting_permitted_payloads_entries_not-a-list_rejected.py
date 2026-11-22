from __future__ import annotations

from typing import Any

import pytest

NON_LIST_ENTRIES_CASES: list[tuple[str, Any]] = [
    ("none", None),
    ("dict", {"headword": "កុមព្យូទ័រ"}),
    ("str", "កុមព្យូទ័រ"),
    ("int", 0),
    ("bool", False),
    ("set", {"entry_one"}),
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
    ("case_label", "bad_entries"),
    NON_LIST_ENTRIES_CASES,
    ids=[label for label, _ in NON_LIST_ENTRIES_CASES],
)
def test_permitted_payload_non_list_entries_is_rejected(
    case_label: str,
    bad_entries: Any,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": bad_entries,
    }

    with pytest.raises(
        AssertionError,
        match="must have a list 'entries'",
    ):
        assert_permitted_payload_shape(
            payload,
            fixture_name=f"synthetic-entries-{case_label}.json",
        )
