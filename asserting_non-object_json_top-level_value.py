from __future__ import annotations

from typing import Any

import pytest

NON_OBJECT_TOP_LEVEL_VALUES: list[tuple[str, Any]] = [
    ("list", [{"outcome": "permitted"}]),
    ("str", "permitted"),
    ("int", 200),
    ("float", 3.14),
    ("bool", False),
    ("null", None),
]


def assert_top_level_json_object(payload: Any, fixture_name: str) -> dict[str, Any]:
    assert isinstance(payload, dict), (
        f"Fixture '{fixture_name}' must decode to a top-level JSON object, "
        f"got {type(payload).__name__}"
    )
    return payload


@pytest.mark.parametrize(
    ("type_label", "non_object_payload"),
    NON_OBJECT_TOP_LEVEL_VALUES,
    ids=[label for label, _ in NON_OBJECT_TOP_LEVEL_VALUES],
)
def test_non_object_top_level_json_value_is_rejected(
    type_label: str,
    non_object_payload: Any,
) -> None:
    with pytest.raises(
        AssertionError,
        match="must decode to a top-level JSON object",
    ):
        assert_top_level_json_object(
            non_object_payload,
            fixture_name=f"synthetic-top-level-{type_label}.json",
        )
