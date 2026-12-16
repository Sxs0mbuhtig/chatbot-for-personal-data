from __future__ import annotations

from typing import Any

import pytest

REQUIRED_COGNATE_FIELDS = ("language", "related_form", "note")

_SAMPLE_COGNATE_VALUES: dict[str, str] = {
    "language": "Thai",
    "related_form": "คอมพิวเตอร์",
    "note": "Modern transliterated cognate",
}


def _extract_cognate_items(
    entry: dict[str, Any], fixture_name: str, entry_index: int
) -> list[Any]:
    for key in ("cognates", "regional_cognates"):
        if key in entry and entry[key] is not None:
            items = entry[key]
            assert isinstance(items, list), (
                f"Permitted fixture '{fixture_name}' entry[{entry_index}].{key} "
                f"must be a list, got {type(items).__name__}"
            )
            return items
    return []


def assert_cognate_fields_on_permitted_payload(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    entries = payload.get("entries", [])
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' field 'entries' must be a list"
    )

    for entry_index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entries[{entry_index}] must be an object"
        )
        cognate_items = _extract_cognate_items(entry, fixture_name, entry_index)

        for cognate_index, cognate in enumerate(cognate_items):
            assert isinstance(cognate, dict), (
                f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                f"cognate[{cognate_index}] must be an object"
            )
            for field in REQUIRED_COGNATE_FIELDS:
                assert field in cognate, (
                    f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                    f"cognate[{cognate_index}] missing required '{field}' field"
                )
                value = cognate[field]
                assert isinstance(value, str) and bool(value.strip()), (
                    f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                    f"cognate[{cognate_index}].{field} must be a non-empty string, "
                    f"got {value!r}"
                )


@pytest.mark.parametrize(
    "missing_field",
    REQUIRED_COGNATE_FIELDS,
    ids=REQUIRED_COGNATE_FIELDS,
)
def test_cognate_entry_missing_required_field_is_rejected(
    missing_field: str,
) -> None:
    incomplete_cognate = {
        key: val for key, val in _SAMPLE_COGNATE_VALUES.items() if key != missing_field
    }
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {
                "headword": "កុមព្យូទ័រ",
                "cognates": [incomplete_cognate],
            }
        ],
    }

    with pytest.raises(
        AssertionError,
        match=f"missing required '{missing_field}' field",
    ):
        assert_cognate_fields_on_permitted_payload(
            payload,
            fixture_name=f"synthetic-missing-{missing_field}.json",
        )
