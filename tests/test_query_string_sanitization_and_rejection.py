from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from conftest import (
    assert_non_empty_string_outcome,
    assert_permitted_payload_shape,
)

DICTIONARY_SEARCH_PATHS: tuple[str, ...] = (
    "/api/v1/dictionary/search",
    "/dictionary/search",
)

UNSAFE_OR_MALFORMED_QUERIES: list[tuple[str, str]] = [
    ("sql_tautology", "' OR '1'='1"),
    ("sql_drop_attempt", "'; DROP TABLE dictionary; --"),
    ("script_tag", "<script>alert('xss')</script>"),
    ("path_traversal", "../../etc/passwd"),
    ("null_byte", "computer\x00term"),
    ("control_chars", "computer\r\n\x07"),
    ("excessive_length", "a" * 2048),
]


def _find_registered_dictionary_search_path(client: TestClient) -> str | None:
    """Return a registered GET dictionary search path from client.app.routes if present."""
    app = getattr(client, "app", None)
    routes = getattr(app, "routes", ()) if app is not None else ()
    registered_get_paths = [
        getattr(route, "path")
        for route in routes
        if isinstance(getattr(route, "path", None), str)
        and "GET" in {str(m).upper() for m in (getattr(route, "methods", None) or ())}
    ]
    for candidate in DICTIONARY_SEARCH_PATHS:
        if candidate in registered_get_paths:
            return candidate
    for path in sorted(registered_get_paths):
        if "dictionary" in path and "search" in path:
            return path
    return None


@pytest.mark.parametrize(
    ("case_label", "bad_query"),
    UNSAFE_OR_MALFORMED_QUERIES,
    ids=[label for label, _ in UNSAFE_OR_MALFORMED_QUERIES],
)
def test_query_string_sanitization_and_unsafe_input_rejection(
    client: TestClient,
    db_session_isolation: Session,
    case_label: str,
    bad_query: str,
) -> None:
    """Verify unsafe or malformed query parameters are sanitized or rejected cleanly."""
    dict_before = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    lineage_before = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM etymology_lineage")
    ).scalar_one()

    target_path = _find_registered_dictionary_search_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary search GET route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_SEARCH_PATHS!r}"
        )

    response = client.get(target_path, params={"q": bad_query})
    assert response.status_code in {200, 400, 403, 422, 429}, (
        f"Unexpected status {response.status_code} for query case '{case_label}' "
        f"at '{target_path}': {response.text}"
    )

    body: dict[str, Any] = response.json()
    if "outcome" in body:
        outcome = assert_non_empty_string_outcome(
            body,
            fixture_name=f"GET {target_path} [{case_label}]",
        )
        if outcome == "permitted":
            assert_permitted_payload_shape(
                body,
                fixture_name=f"GET {target_path} sanitized [{case_label}]",
            )
            serialized_body = str(body)
            assert "<script>" not in serialized_body.lower(), (
                f"Unsanitized script tag leaked into response for '{case_label}'"
            )
            assert "drop table" not in serialized_body.lower(), (
                f"Unsanitized SQL fragment leaked into response for '{case_label}'"
            )
        else:
            assert (
                "reason" in body
                and isinstance(body["reason"], str)
                and body["reason"].strip()
            ), (
                f"Expected non-empty string 'reason' for non-permitted outcome '{outcome}' "
                f"in case '{case_label}'"
            )

    dict_after = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    lineage_after = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM etymology_lineage")
    ).scalar_one()

    assert dict_after == dict_before, (
        f"Query case '{case_label}' mutated dictionary count from "
        f"{dict_before} to {dict_after}"
    )
    assert lineage_after == lineage_before, (
        f"Query case '{case_label}' mutated etymology_lineage count from "
        f"{lineage_before} to {lineage_after}"
    )
