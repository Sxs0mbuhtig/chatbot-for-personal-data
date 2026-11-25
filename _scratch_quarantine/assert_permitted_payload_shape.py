from __future__ import annotations

from typing import Any

import pytest

REQUIRED_PERMITTED_FIELDS = ("sanitized_query", "entries")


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
    "missing_field",
    REQUIRED_PERMITTED_FIELDS,
    ids=REQUIRED_PERMITTED_FIELDS,
)
def test_permitted_payload_missing_required_field_is_rejected(
    missing_field: str,
) -> None:
    base_permitted_payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {
                "headword": "កុមព្យូទ័រ",
                "cognates": [
                    {
                        "language": "Thai",
                        "related_form": "คอมพิวเตอร์",
                        "note": "Modern transliterated cognate",
                    }
                ],
            }
        ],
    }
    incomplete_payload = {
        key: value
        for key, value in base_permitted_payload.items()
        if key != missing_field
    }

    with pytest.raises(
        AssertionError,
        match=f"missing required '{missing_field}' field",
    ):
        assert_permitted_payload_shape(
            incomplete_payload,
            fixture_name=f"synthetic-missing-{missing_field}.json",
        )
