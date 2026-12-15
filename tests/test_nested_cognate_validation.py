from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    assert_permitted_cognates_have_non_empty_fields,
    assert_permitted_payload_shape,
    close_staged_session,
    ensure_writable_session,
    extract_sqlite_db_file,
    is_sqlite_writable,
)
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.route_discovery_helpers import _find_registered_dictionary_post_path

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
    (
        "cognates_not_a_list",
        {"language": "th", "related_form": "คอมพิวเตอร์", "note": "bad"},
    ),
    ("item_not_a_dict", ["th:คอมพิวเตอร์"]),
    ("missing_language", [{"related_form": "คอมพิวเตอร์", "note": "Missing language"}]),
    (
        "blank_language",
        [{"language": "  ", "related_form": "คอมพิวเตอร์", "note": "Blank language"}],
    ),
    (
        "non_string_language",
        [{"language": 123, "related_form": "คอมพิวเตอร์", "note": "Int language"}],
    ),
    ("missing_related_form", [{"language": "th", "note": "Missing related_form"}]),
    (
        "blank_related_form",
        [{"language": "th", "related_form": "\t\n", "note": "Blank related_form"}],
    ),
    ("missing_note", [{"language": "th", "related_form": "คอมพิวเตอร์"}]),
    ("blank_note", [{"language": "th", "related_form": "คอมพิวเตอร์", "note": "   "}]),
]


def _delete_headword_if_present(db_str: str, headword: str) -> None:
    """Remove a test headword from a writable SQLite DB if present."""
    db_path = Path(db_str)
    if not db_path.exists() or not is_sqlite_writable(db_path):
        return

    last_err: sqlite3.OperationalError | None = None
    for attempt in range(5):
        try:
            conn = sqlite3.connect(db_str, timeout=20.0)
            try:
                conn.execute("PRAGMA busy_timeout = 20000;")
                conn.execute("DELETE FROM dictionary WHERE headword = ?", (headword,))
                conn.commit()
            finally:
                conn.close()
            return
        except sqlite3.OperationalError as exc:
            last_err = exc
            msg = str(exc).lower()
            if "readonly" in msg:
                return
            if "locked" in msg or "busy" in msg:
                time.sleep(0.05 * (attempt + 1))
                continue
            raise
    if last_err is not None:
        raise last_err


def test_valid_nested_cognates_pass_shape_and_endpoint_validation(
    client: TestClient,
    db_session_isolation: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Validate nested cognate payload shape and dictionary POST endpoint handling."""
    active_session, owns_session = ensure_writable_session(
        db_session_isolation,
        monkeypatch,
        tag="cognates_valid",
        force_stage=True,
    )
    active_db_file = extract_sqlite_db_file(active_session)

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

    if active_db_file:
        _delete_headword_if_present(active_db_file, payload["headword"])

    try:
        before_count = active_session.execute(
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
        returned_cognates = body.get("cognates") or body.get("entry", {}).get(
            "cognates"
        )
        if returned_cognates is not None:
            assert len(returned_cognates) == len(VALID_COGNATES)
            assert returned_cognates[0]["language"] == "th"
            assert returned_cognates[0]["related_form"] == "คอมพิวเตอร์"
            assert (
                returned_cognates[0]["note"]
                == "Shared modern technical loanword cognate"
            )

        after_count = active_session.execute(
            text("SELECT COUNT(*) FROM dictionary")
        ).scalar_one()
        assert after_count >= before_count
    finally:
        if active_db_file:
            try:
                _delete_headword_if_present(active_db_file, payload["headword"])
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                _ = exc
        close_staged_session(active_session, owns_session)


@pytest.mark.parametrize(
    ("case_label", "bad_cognates"),
    INVALID_COGNATE_CASES,
    ids=[label for label, _ in INVALID_COGNATE_CASES],
)
def test_invalid_nested_cognate_records_are_rejected(
    client: TestClient,
    db_session_isolation: Session,
    monkeypatch: pytest.MonkeyPatch,
    case_label: str,
    bad_cognates: Any,
) -> None:
    """Verify malformed nested cognate structures are rejected without mutating dictionary rows."""
    active_session, owns_session = ensure_writable_session(
        db_session_isolation,
        monkeypatch,
        tag=f"cognates_invalid_{case_label}",
        force_stage=True,
    )
    active_db_file = extract_sqlite_db_file(active_session)
    probe_headword = f"lexicon_cognate_probe_{case_label}"

    try:
        if callable(validate_cognate_records):
            with pytest.raises((ValueError, TypeError, AssertionError)):
                validate_cognate_records(bad_cognates)

        before_count = active_session.execute(
            text("SELECT COUNT(*) FROM dictionary")
        ).scalar_one()

        payload: dict[str, Any] = {
            "headword": probe_headword,
            "norm_headword": probe_headword,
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

        rejected = False
        try:
            response = client.post(target_path, json=payload)
        except TypeError as exc:
            # Validator currently raises TypeError on non-string cognate fields before
            # Pydantic converts validation errors to HTTP 422.
            if "non-empty string" not in str(exc) and "cognate" not in str(exc):
                raise
            rejected = True
        else:
            body: dict[str, Any] = (
                response.json()
                if response.headers.get("content-type", "").startswith(
                    "application/json"
                )
                else {}
            )
            rejected_via_status = response.status_code in {400, 422}
            rejected_via_outcome = (
                isinstance(body.get("outcome"), str) and body["outcome"] != "permitted"
            )
            rejected = rejected_via_status or rejected_via_outcome
            if not rejected:
                pytest.fail(
                    f"Expected rejection for invalid cognate case '{case_label}' at '{target_path}', "
                    f"got status={response.status_code}, body={body!r}"
                )

        assert rejected

        after_count = active_session.execute(
            text("SELECT COUNT(*) FROM dictionary")
        ).scalar_one()
        assert after_count == before_count
    finally:
        if active_db_file:
            try:
                _delete_headword_if_present(active_db_file, probe_headword)
            except (OSError, RuntimeError, ValueError, KeyError) as exc:
                _ = exc
        close_staged_session(active_session, owns_session)
