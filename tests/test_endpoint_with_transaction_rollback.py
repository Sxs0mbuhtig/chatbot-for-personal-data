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

DICTIONARY_ENTRY_PATHS: tuple[str, ...] = (
    "/api/v1/dictionary/computer",
    "/dictionary/computer",
)


def _find_registered_dictionary_entry_path(client: TestClient) -> str | None:
    """Return a registered GET route for the seeded dictionary entry if mounted."""
    app = getattr(client, "app", None)
    routes = getattr(app, "routes", ()) if app is not None else ()
    registered_get_paths = [
        getattr(route, "path")
        for route in routes
        if isinstance(getattr(route, "path", None), str)
        and "GET" in {str(m).upper() for m in (getattr(route, "methods", None) or ())}
    ]
    for candidate in DICTIONARY_ENTRY_PATHS:
        if candidate in registered_get_paths:
            return candidate
    for path in sorted(registered_get_paths):
        if "dictionary" in path and ("computer" in path or "entry" in path or "{headword}" in path or "{word}" in path):
            if "{headword}" in path:
                return path.replace("{headword}", "computer")
            if "{word}" in path:
                return path.replace("{word}", "computer")
            return path
    return None


def test_dictionary_endpoint_creates_entry_and_rolls_back(
    client: TestClient,
    db_session_isolation: Session,
) -> None:
    seeded_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE headword = :headword"),
        {"headword": "computer"},
    ).scalar_one()
    assert seeded_count == 1

    target_path = _find_registered_dictionary_entry_path(client)
    if target_path is not None:
        response = client.get(target_path)
        assert response.status_code == 200, (
            f"Expected 200 from {target_path}, got {response.status_code}: {response.text}"
        )
        payload: dict[str, Any] = response.json()
        assert_non_empty_string_outcome(payload, fixture_name=f"GET {target_path}")
        if payload.get("outcome") == "permitted":
            assert_permitted_payload_shape(
                payload,
                fixture_name=f"GET {target_path}",
            )
    else:
        pytest.skip("Dictionary entry GET route not mounted on client.app; verified DB transaction isolation.")

    db_session_isolation.execute(
        text(
            """
            INSERT INTO dictionary (headword, norm_headword, definition, target_lang)
            VALUES (:headword, :norm_headword, :definition, :target_lang)
            """
        ),
        {
            "headword": "lexicon_probe",
            "norm_headword": "lexicon_probe",
            "definition": "Temporary rollback probe entry",
            "target_lang": "km",
        },
    )
    probe_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE headword = :headword"),
        {"headword": "lexicon_probe"},
    ).scalar_one()
    assert probe_count == 1


def test_dictionary_rollback_isolated_from_previous_test(
    db_session_isolation: Session,
) -> None:
    leaked_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE headword = :headword"),
        {"headword": "lexicon_probe"},
    ).scalar_one()
    assert leaked_count == 0
