from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

DICTIONARY_POST_PATHS: tuple[str, ...] = ("/api/v1/dictionary", "/dictionary")

INVALID_POST_PAYLOADS: list[tuple[str, dict[str, Any]]] = [
    (
        "missing_headword",
        {
            "norm_headword": "lexicon_missing_hw",
            "definition": "សាកល្បងពាក្យ",
            "target_lang": "km",
        },
    ),
    (
        "missing_definition",
        {
            "headword": "lexicon_missing_def",
            "norm_headword": "lexicon_missing_def",
            "target_lang": "km",
        },
    ),
    (
        "missing_target_lang",
        {
            "headword": "lexicon_missing_lang",
            "norm_headword": "lexicon_missing_lang",
            "definition": "Lexicon entry without target language",
        },
    ),
    (
        "blank_headword",
        {
            "headword": "   \t\n ",
            "norm_headword": "",
            "definition": "Blank headword probe",
            "target_lang": "km",
        },
    ),
    (
        "empty_payload",
        {},
    ),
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


@pytest.mark.parametrize(
    ("case_label", "bad_payload"),
    INVALID_POST_PAYLOADS,
    ids=[label for label, _ in INVALID_POST_PAYLOADS],
)
def test_post_dictionary_missing_or_blank_required_fields_is_rejected(
    client: TestClient,
    db_session_isolation: Session,
    case_label: str,
    bad_payload: dict[str, Any],
) -> None:
    """Verify missing or blank required fields are rejected on the dictionary POST path."""
    before_total = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()

    target_path = _find_registered_dictionary_post_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary POST route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_POST_PATHS!r}"
        )

    response = client.post(target_path, json=bad_payload)
    assert response.status_code in {400, 422}, (
        f"Expected 400 or 422 for case '{case_label}' at '{target_path}', "
        f"got {response.status_code}: {response.text}"
    )

    after_total = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    assert after_total == before_total, (
        f"Rejected request '{case_label}' mutated dictionary row count "
        f"from {before_total} to {after_total}"
    )
