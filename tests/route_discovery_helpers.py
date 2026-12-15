from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

try:
    from tests import conftest as km_conftest  # type: ignore[attr-defined]
except (ImportError, AttributeError, RuntimeError):  # pragma: no cover
    km_conftest = None

try:
    from extract_reason_enums_by_outcome import (
        extract_reason_enums_by_outcome,  # type: ignore[no-redef]
    )
except (ImportError, AttributeError, RuntimeError):  # pragma: no cover
    extract_reason_enums_by_outcome = None

DICTIONARY_SEARCH_PATHS: tuple[str, ...] = (
    "/v1/dictionary/search",
    "/api/v1/dictionary/search",
    "/dictionary/search",
)

DICTIONARY_POST_PATHS: tuple[str, ...] = (
    "/v1/dictionary",
    "/v1/dictionary/entries",
    "/api/v1/dictionary/entries",
    "/dictionary/entries",
)


def _find_registered_dictionary_post_path(client: TestClient) -> str | None:
    """Return a registered POST dictionary path from client.app.routes if present."""
    app = getattr(client, "app", None)
    routes = getattr(app, "routes", ()) if app is not None else ()
    registered_post_paths = [
        route.path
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


def _find_registered_dictionary_search_path(client: TestClient) -> str | None:
    """Return a registered GET dictionary search path from client.app.routes if present."""
    app = getattr(client, "app", None)
    routes = getattr(app, "routes", ()) if app is not None else ()
    registered_get_paths = [
        route.path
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


def _get_extracted_reason_enums(contract: dict[str, Any]) -> dict[str, set[str]]:
    """Extract reason code sets keyed by outcome from a contract or helper."""
    fn = (
        getattr(km_conftest, "extract_reason_enums_by_outcome", None)
        if km_conftest is not None
        else None
    )
    if callable(fn):
        raw = fn(contract)
        if isinstance(raw, dict):
            return {str(k): {str(item) for item in v} for k, v in raw.items()}

    if callable(extract_reason_enums_by_outcome):
        raw = extract_reason_enums_by_outcome(contract)
        if isinstance(raw, dict):
            return {str(k): {str(item) for item in v} for k, v in raw.items()}

    mapping: dict[str, set[str]] = {}
    schemas = contract.get("components", {}).get("schemas", {})
    if not isinstance(schemas, dict):
        return mapping

    for schema_obj in schemas.values():
        if not isinstance(schema_obj, dict):
            continue
        props = schema_obj.get("properties", {})
        if not isinstance(props, dict):
            continue

        outcome_enum = (
            props.get("outcome", {}).get("enum")
            if isinstance(props.get("outcome"), dict)
            else None
        )
        reason_enum = (
            props.get("reason", {}).get("enum")
            if isinstance(props.get("reason"), dict)
            else None
        )
        if isinstance(outcome_enum, list) and isinstance(reason_enum, list):
            for outcome_val in outcome_enum:
                mapping.setdefault(str(outcome_val), set()).update(
                    str(code) for code in reason_enum
                )

    return mapping
