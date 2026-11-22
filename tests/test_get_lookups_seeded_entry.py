from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from conftest import assert_non_empty_string_outcome

SEEDED_COMPUTER_GET_CASES: list[tuple[str, tuple[str, ...], dict[str, Any] | None]] = [
    (
        "path_lookup",
        (
            "/api/v1/dictionary/computer",
            "/dictionary/computer",
        ),
        None,
    ),
    (
        "query_lookup",
        (
            "/api/v1/dictionary/search",
            "/dictionary/search",
        ),
        {"q": "computer"},
    ),
]


def _find_registered_get_path(client: TestClient, candidate_paths: tuple[str, ...]) -> str | None:
    """Return the first matching registered GET route from client.app.routes, if mounted."""
    app = getattr(client, "app", None)
    routes = getattr(app, "routes", ()) if app is not None else ()
    registered_get_paths: list[str] = []
    for route in routes:
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or ()
        if isinstance(path, str) and "GET" in {str(m).upper() for m in methods}:
            registered_get_paths.append(path)

    for candidate in candidate_paths:
        if candidate in registered_get_paths:
            return candidate

    for candidate in candidate_paths:
        suffix = candidate.removeprefix("/api/v1")
        for path in sorted(registered_get_paths):
            if path == suffix or path.endswith(suffix):
                return path

    return None


def _extract_matching_entries(body: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(body.get("entries"), list):
        return [item for item in body["entries"] if isinstance(item, dict)]
    if isinstance(body.get("results"), list):
        return [item for item in body["results"] if isinstance(item, dict)]
    if isinstance(body.get("entry"), dict):
        return [body["entry"]]
    if "headword" in body or "norm_headword" in body:
        return [body]
    return []


@pytest.mark.parametrize(
    ("case_label", "candidate_paths", "query_params"),
    SEEDED_COMPUTER_GET_CASES,
    ids=[label for label, _, _ in SEEDED_COMPUTER_GET_CASES],
)
def test_get_seeded_computer_entry_via_client_and_db_isolation(
    client: TestClient,
    db_session_isolation: Session,
    case_label: str,
    candidate_paths: tuple[str, ...],
    query_params: dict[str, Any] | None,
) -> None:
    seeded_row = (
        db_session_isolation.execute(
            text(
                """
                SELECT headword, norm_headword
                FROM dictionary
                WHERE norm_headword = :term OR headword = :term
                LIMIT 1
                """
            ),
            {"term": "computer"},
        )
        .mappings()
        .one_or_none()
    )
    assert seeded_row is not None, (
        "Expected seeded 'computer' entry in dictionary table before GET lookup"
    )

    before_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()

    target_path = _find_registered_get_path(client, candidate_paths)
    if target_path is None:
        pytest.skip(
            f"No dictionary GET route registered for '{case_label}'; "
            f"checked candidates {candidate_paths!r}"
        )

    response = client.get(target_path, params=query_params)
    assert response.status_code == 200, (
        f"Expected 200 for '{case_label}' ({target_path}), "
        f"got {response.status_code}: {response.text}"
    )

    body: dict[str, Any] = response.json()
    if "outcome" in body:
        outcome = assert_non_empty_string_outcome(
            body,
            fixture_name=f"GET {target_path} [{case_label}]",
        )
        assert outcome == "permitted", (
            f"Expected 'permitted' outcome for seeded 'computer' lookup "
            f"'{case_label}', got {outcome!r}"
        )

    matched_entries = _extract_matching_entries(body)
    assert matched_entries, (
        f"Expected entry data in response for '{case_label}', got {body!r}"
    )

    headwords = {
        str(entry.get("norm_headword") or entry.get("headword") or "").strip().lower()
        for entry in matched_entries
    }
    assert "computer" in headwords, (
        f"Expected 'computer' in returned entries for '{case_label}', "
        f"found headwords {sorted(headwords)}"
    )

    after_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary")
    ).scalar_one()
    assert after_count == before_count
