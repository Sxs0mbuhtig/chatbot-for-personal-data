from __future__ import annotations

from typing import Any

import pytest

REQUIRED_COGNATE_FIELDS = ("language", "related_form", "note")
NON_STRING_VALUES: tuple[tuple[str, Any], ...] = (
    ("none", None),
    ("int", 123),
    ("float", 4.5),
    ("bool", False),
    ("list", ["Thai"]),
    ("dict", {"value": "Thai"}),
)

_SAMPLE_COGNATE_VALUES: dict[str, str] = {
    "language": "Thai",
    "related_form": "คอมพิวเตอร์",
    "note": "Modern transliterated cognate",
}


def _extract_cognate_items(
    entry: dict[str, Any],
    fixture_name: str,
    entry_index: int,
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
    ("field_name", "bad_value"),
    [
        (field, bad_val)
        for field in REQUIRED_COGNATE_FIELDS
        for _, bad_val in NON_STRING_VALUES
    ],
    ids=[
        f"{field}-{type_label}"
        for field in REQUIRED_COGNATE_FIELDS
        for type_label, _ in NON_STRING_VALUES
    ],
)
def test_non_string_cognate_field_value_is_rejected(
    field_name: str,
    bad_value: Any,
) -> None:
    cognate_with_non_string = {**_SAMPLE_COGNATE_VALUES, field_name: bad_value}
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {
                "headword": "កុមព្យូទ័រ",
                "cognates": [cognate_with_non_string],
            }
        ],
    }

    with pytest.raises(
        AssertionError,
        match="must be a non-empty string",
    ):
        assert_cognate_fields_on_permitted_payload(
            payload,
            fixture_name=f"synthetic-non-string-{field_name}.json",
        )
