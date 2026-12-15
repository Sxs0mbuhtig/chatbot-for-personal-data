from __future__ import annotations

import re
from typing import Any

import pytest
from conftest import (
    assert_non_empty_string_outcome,
    assert_permitted_payload_shape,
)
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

DICTIONARY_ENTRY_PATHS: tuple[str, ...] = (
    "/api/v1/dictionary/computer",
    "/dictionary/computer",
)


def _collect_get_paths(obj: Any, prefix: str = "") -> set[str]:
    """Recursively collect GET route paths across APIRoute, Router, Mount, and _IncludedRouter."""
    paths: set[str] = set()
    if obj is None:
        return paths

    clean_prefix = prefix.rstrip("/")

    if type(obj).__name__ == "_IncludedRouter":
        ctx = getattr(obj, "include_context", None)
        orig = getattr(obj, "original_router", None)
        ctx_prefix = (getattr(ctx, "prefix", "") or "").rstrip("/")
        combined_prefix = f"{clean_prefix}{ctx_prefix}" if ctx_prefix else clean_prefix
        if orig is not None:
            paths.update(_collect_get_paths(orig, combined_prefix))
        return paths

    if hasattr(obj, "app") and hasattr(obj, "path") and not hasattr(obj, "methods"):
        mount_path = (getattr(obj, "path", "") or "").rstrip("/")
        combined_prefix = f"{clean_prefix}{mount_path}" if mount_path else clean_prefix
        paths.update(_collect_get_paths(obj.app, combined_prefix))
        return paths

    routes = getattr(obj, "routes", None)
    if routes is not None:
        obj_prefix = (getattr(obj, "prefix", "") or "").rstrip("/")
        combined_prefix = f"{clean_prefix}{obj_prefix}" if obj_prefix else clean_prefix
        for child in routes:
            paths.update(_collect_get_paths(child, combined_prefix))
        return paths

    route_path = getattr(obj, "path", None)
    methods = getattr(obj, "methods", None) or ()
    if isinstance(route_path, str) and "GET" in {str(m).upper() for m in methods}:
        normalized_route_path = (
            route_path if route_path.startswith("/") else f"/{route_path}"
        )
        full_path = (
            f"{clean_prefix}{normalized_route_path}"
            if clean_prefix
            else normalized_route_path
        )
        paths.add(full_path)

    return paths


def _collect_openapi_get_paths(app: Any) -> set[str]:
    """Collect GET paths from FastAPI OpenAPI schema if available."""
    paths: set[str] = set()
    if app is None or not callable(getattr(app, "openapi", None)):
        return paths
    try:
        schema = app.openapi()
    except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
        _ = exc
        return paths
    raw_paths = schema.get("paths") if isinstance(schema, dict) else None
    if not isinstance(raw_paths, dict):
        return paths
    for path_key, methods_map in raw_paths.items():
        if (
            isinstance(path_key, str)
            and isinstance(methods_map, dict)
            and any(str(m).lower() == "get" for m in methods_map)
        ):
            paths.add(path_key if path_key.startswith("/") else f"/{path_key}")
    return paths


def _substitute_path_params(route_template: str, term: str = "computer") -> str:
    """Replace any path parameter placeholder (e.g. {term}, {headword}, {word}) with term."""
    return re.sub(r"\{[^/}]+\}", term, route_template)


def _route_template_matches_concrete_path(
    route_template: str, concrete_path: str
) -> bool:
    """Return True if a FastAPI route template matches concrete_path."""
    if "{" not in route_template:
        return route_template == concrete_path
    pattern = "^" + re.sub(r"\{[^/}]+\}", r"[^/]+", re.escape(route_template)) + "$"
    return re.match(pattern, concrete_path) is not None


def _find_registered_dictionary_entry_path(
    client: TestClient,
) -> tuple[str | None, list[str]]:
    """Return a concrete GET route for the seeded dictionary entry if mounted."""
    app = getattr(client, "app", None)
    registered_get_paths = sorted(
        _collect_get_paths(app) | _collect_openapi_get_paths(app)
    )

    for candidate in DICTIONARY_ENTRY_PATHS:
        if candidate in registered_get_paths:
            return candidate, registered_get_paths

    for candidate in DICTIONARY_ENTRY_PATHS:
        for route_tmpl in registered_get_paths:
            if _route_template_matches_concrete_path(route_tmpl, candidate):
                return candidate, registered_get_paths

    for path in registered_get_paths:
        if "dictionary" in path and any(
            token in path
            for token in ("computer", "entry", "{term}", "{headword}", "{word}")
        ):
            return _substitute_path_params(path, "computer"), registered_get_paths

    return None, registered_get_paths


def test_dictionary_endpoint_creates_entry_and_rolls_back(
    client: TestClient,
    writable_db_session: Session,
) -> None:
    seeded_count = writable_db_session.execute(
        text(
            """
            SELECT COUNT(*)
            FROM dictionary
            WHERE LOWER(TRIM(headword)) = :headword OR LOWER(TRIM(norm_headword)) = :headword
            """
        ),
        {"headword": "computer"},
    ).scalar_one()
    assert seeded_count >= 1

    target_path, discovered_paths = _find_registered_dictionary_entry_path(client)
    if target_path is None:
        pytest.fail(
            f"Dictionary entry GET route not mounted on client.app; "
            f"checked candidates {DICTIONARY_ENTRY_PATHS!r}, discovered GET paths {discovered_paths!r}"
        )

    response = client.get(target_path)
    assert response.status_code == 200, (
        f"Expected 200 from {target_path}, got {response.status_code}: {response.text}"
    )
    payload: dict[str, Any] = response.json()
    if "outcome" in payload:
        assert_non_empty_string_outcome(payload, fixture_name=f"GET {target_path}")
        if payload.get("outcome") == "permitted":
            assert_permitted_payload_shape(
                payload,
                fixture_name=f"GET {target_path}",
            )

    writable_db_session.execute(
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
    probe_count = writable_db_session.execute(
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
