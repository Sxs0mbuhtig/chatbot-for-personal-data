from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

POST_PATHS: tuple[str, ...] = ("/api/v1/dictionary", "/dictionary")

INVALID_TARGET_LANG_CASES: list[tuple[str, Any]] = [
    ("none", None),
    ("int", 123),
    ("float", 2.0),
    ("bool_true", True),
    ("bool_false", False),
    ("list", ["km"]),
    ("dict", {"code": "km"}),
    ("empty_str", ""),
    ("spaces_only", "   "),
    ("tab_and_newline", " \t\n "),
    ("unsupported_code", "xx"),
    ("malformed_code", "not_a_valid_lang!"),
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
    for candidate in POST_PATHS:
        if candidate in registered_post_paths:
            return candidate
    for path in sorted(registered_post_paths):
        if "dictionary" in path:
            return path
    return None


@pytest.mark.parametrize(
    ("case_label", "bad_target_lang"),
    INVALID_TARGET_LANG_CASES,
    ids=[label for label, _ in INVALID_TARGET_LANG_CASES],
)
def test_post_dictionary_non_string_or_invalid_target_lang_is_rejected(
    client: TestClient,
    db_session_isolation: Session,
    case_label: str,
    bad_target_lang: Any,
) -> None:
    """Verify invalid or non-string target_lang values are rejected on the dictionary POST path."""
    headword = f"lexicon_lang_probe_{case_label}"
    before_total = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()

    target_path = _find_registered_dictionary_post_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary POST route registered on FastAPI app; "
            f"checked candidates {POST_PATHS!r}"
        )

    payload: dict[str, Any] = {
        "headword": headword,
        "norm_headword": headword,
        "definition": "Target language validation probe entry",
        "target_lang": bad_target_lang,
    }

    response = client.post(target_path, json=payload)
    assert response.status_code in {400, 422}, (
        f"Expected 400 or 422 for invalid target_lang '{case_label}' "
        f"({bad_target_lang!r}) at '{target_path}', got {response.status_code}: {response.text}"
    )

    after_total = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    assert after_total == before_total, (
        f"Rejected target_lang case '{case_label}' altered dictionary count "
        f"from {before_total} to {after_total}"
    )
