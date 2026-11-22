from __future__ import annotations

from typing import Any

import pytest

NON_STRING_SANITIZED_QUERIES: list[tuple[str, Any]] = [
    ("none", None),
    ("int", 123),
    ("float", 4.5),
    ("bool", False),
    ("list", ["កុមព្យូទ័រ"]),
    ("dict", {"query": "កុមព្យូទ័រ"}),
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
    ("type_label", "bad_sanitized_query"),
    NON_STRING_SANITIZED_QUERIES,
    ids=[label for label, _ in NON_STRING_SANITIZED_QUERIES],
)
def test_non_string_sanitized_query_is_rejected(
    type_label: str,
    bad_sanitized_query: Any,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": bad_sanitized_query,
        "entries": [],
    }

    with pytest.raises(
        AssertionError,
        match="must have a non-empty string 'sanitized_query'",
    ):
        assert_permitted_payload_shape(
            payload,
            fixture_name=f"synthetic-sanitized-type-{type_label}.json",
        )
