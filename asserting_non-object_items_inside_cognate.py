from __future__ import annotations

from typing import Any

import pytest

COGNATE_CONTAINER_FIELDS: tuple[str, str] = ("cognates", "regional_cognates")
REQUIRED_COGNATE_FIELDS = ("language", "related_form", "note")

NON_OBJECT_COGNATE_ITEMS: list[tuple[str, Any]] = [
    ("none", None),
    ("str", "คอมพิวเตอร์"),
    ("int", 10),
    ("float", 3.14),
    ("bool", True),
    ("list", ["Thai", "คอมพิวเตอร์"]),
]


def _extract_cognate_items(
    entry: dict[str, Any],
    fixture_name: str,
    entry_index: int,
) -> list[Any]:
    for key in COGNATE_CONTAINER_FIELDS:
        if key in entry:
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
    "container_field",
    COGNATE_CONTAINER_FIELDS,
    ids=COGNATE_CONTAINER_FIELDS,
)
@pytest.mark.parametrize(
    ("item_label", "bad_item"),
    NON_OBJECT_COGNATE_ITEMS,
    ids=[label for label, _ in NON_OBJECT_COGNATE_ITEMS],
)
def test_non_object_item_inside_cognate_list_is_rejected(
    container_field: str,
    item_label: str,
    bad_item: Any,
) -> None:
    payload: dict[str, Any] = {
        "outcome": "permitted",
        "reason": "query_permitted",
        "sanitized_query": "កុមព្យូទ័រ",
        "entries": [
            {
                "headword": "កុមព្យូទ័រ",
                container_field: [bad_item],
            }
        ],
    }

    with pytest.raises(
        AssertionError,
        match=r"cognate\[0\] must be an object",
    ):
        assert_cognate_fields_on_permitted_payload(
            payload,
            fixture_name=f"synthetic-{container_field}-item-{item_label}.json",
        )
