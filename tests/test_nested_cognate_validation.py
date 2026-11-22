from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from conftest import (
    assert_permitted_cognates_have_non_empty_fields,
    assert_permitted_payload_shape,
)

try:
    from reference_python_validation_module import validate_cognate_records
except ImportError:
    validate_cognate_records = None  # type: ignore[assignment]

DICTIONARY_POST_PATHS: tuple[str, ...] = ("/api/v1/dictionary", "/dictionary")

VALID_COGNATES: list[dict[str, str]] = [
    {
        "language": "th",
        "related_form": "คอมพิวเตอร์",
        "note": "Shared modern technical loanword cognate",
    },
    {
        "language": "lo",
        "related_form": "ຄອມພິວເຕີ",
        "note": "Mainland Southeast Asian cognate form",
    },
]

INVALID_COGNATE_CASES: list[tuple[str, Any]] = [
    ("cognates_not_a_list", {"language": "th", "related_form": "คอมพิวเตอร์", "note": "bad"}),
    ("item_not_a_dict", ["th:คอมพิวเตอร์"]),
    ("missing_language", [{"related_form": "คอมพิวเตอร์", "note": "Missing language"}]),
    ("blank_language", [{"language": "  ", "related_form": "คอมพิวเตอร์", "note": "Blank language"}]),
    ("non_string_language", [{"language": 123, "related_form": "คอมพิวเตอร์", "note": "Int language"}]),
    ("missing_related_form", [{"language": "th", "note": "Missing related_form"}]),
    ("blank_related_form", [{"language": "th", "related_form": "\t\n", "note": "Blank related_form"}]),
    ("missing_note", [{"language": "th", "related_form": "คอมพิวเตอร์"}]),
    ("blank_note", [{"language": "th", "related_form": "คอมพิวเตอร์", "note": "   "}]),
]


def _find_registered_dictionary_post_path(client: TestClient) -> str | None:
    """Return a registered dictionary POST path from client.app.routes if present."""
    app = getattr(client, "app", None)
    routes = getattr(app, "routes", ()) if app is not None else ()
    registered_post_paths = [
        getattr(route, "path")
        for route in routes
        if isinstance(getattr(route, "path", None), str)
        and "POST" in {str(m).upper() for m in (getattr(route, "methods", None) or ())}
    ]
    for candidate in DICTIONARY_POST_PATHS:
        if candidate in registered_post_paths:
            return candidate
    for path in sorted(registered_post_paths):
        if "dictionary" in path:
            return path
    return None


def test_valid_nested_cognates_pass_shape_and_endpoint_validation(
    client: TestClient,
    db_session_isolation: Session,
) -> None:
    """Validate nested cognate payload shape and dictionary POST endpoint handling."""
    payload: dict[str, Any] = {
        "headword": "កុមព្យូទ័រ",
        "norm_headword": "កុមព្យូទ័រ",
        "definition": "Lexicon entry with valid nested cognates",
        "target_lang": "km",
        "cognates": VALID_COGNATES,
    }

    assert_permitted_payload_shape(
        payload,
        fixture_name="valid_nested_cognates_payload",
    )
    assert_permitted_cognates_have_non_empty_fields(
        {"entries": [payload]},
        fixture_name="valid_nested_cognates_payload",
    )
    if callable(validate_cognate_records):
        validate_cognate_records(payload["cognates"])

    before_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()

    target_path = _find_registered_dictionary_post_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary POST route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_POST_PATHS!r}"
        )

    response = client.post(target_path, json=payload)
    assert response.status_code in {200, 201}, (
        f"Expected 200/201 for valid cognates payload at '{target_path}', "
        f"got {response.status_code}: {response.text}"
    )

    body: dict[str, Any] = response.json()
    returned_cognates = body.get("cognates") or body.get("entry", {}).get("cognates")
    if returned_cognates is not None:
        assert len(returned_cognates) == len(VALID_COGNATES)
        assert returned_cognates[0]["language"] == "th"
        assert returned_cognates[0]["related_form"] == "คอมพิวเตอร์"
        assert returned_cognates[0]["note"] == "Shared modern technical loanword cognate"

    after_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    assert after_count >= before_count


@pytest.mark.parametrize(
    ("case_label", "bad_cognates"),
    INVALID_COGNATE_CASES,
    ids=[label for label, _ in INVALID_COGNATE_CASES],
)
def test_invalid_nested_cognate_records_are_rejected(
    client: TestClient,
    db_session_isolation: Session,
    case_label: str,
    bad_cognates: Any,
) -> None:
    """Verify malformed nested cognate structures are rejected without mutating dictionary rows."""
    if callable(validate_cognate_records):
        with pytest.raises((ValueError, TypeError, AssertionError)):
            validate_cognate_records(bad_cognates)

    before_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()

    payload: dict[str, Any] = {
        "headword": f"lexicon_cognate_probe_{case_label}",
        "norm_headword": f"lexicon_cognate_probe_{case_label}",
        "definition": "Invalid nested cognate probe",
        "target_lang": "km",
        "cognates": bad_cognates,
    }

    target_path = _find_registered_dictionary_post_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary POST route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_POST_PATHS!r}"
        )

    response = client.post(target_path, json=payload)
    body: dict[str, Any] = (
        response.json()
        if response.headers.get("content-type", "").startswith("application/json")
        else {}
    )
    rejected_via_status = response.status_code in {400, 422}
    rejected_via_outcome = (
        isinstance(body.get("outcome"), str) and body["outcome"] != "permitted"
    )

    assert rejected_via_status or rejected_via_outcome, (
        f"Expected rejection for invalid cognate case '{case_label}' at '{target_path}', "
        f"got status={response.status_code}, body={body!r}"
    )

    after_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    assert after_count == before_count
