from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

DICTIONARY_POST_PATHS: tuple[str, ...] = ("/api/v1/dictionary", "/dictionary")

VARIANT_DUPLICATE_CASES: list[tuple[str, str, str, str]] = [
    (
        "leading_trailing_spaces",
        "lexicon_variant_probe",
        "  lexicon_variant_probe  ",
        "lexicon_variant_probe",
    ),
    (
        "tab_and_newline_padded",
        "lexicon_variant_probe",
        "\tlexicon_variant_probe\n",
        "lexicon_variant_probe",
    ),
    (
        "uppercase_headword",
        "lexicon_case_probe",
        "LEXICON_CASE_PROBE",
        "lexicon_case_probe",
    ),
    (
        "mixed_case_and_padded",
        "lexicon_case_probe",
        "  Lexicon_Case_Probe \r\n",
        "lexicon_case_probe",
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
    ("variant_label", "canonical_headword", "variant_headword", "norm_headword"),
    VARIANT_DUPLICATE_CASES,
    ids=[label for label, _, _, _ in VARIANT_DUPLICATE_CASES],
)
def test_whitespace_padded_and_case_variant_headwords_are_rejected(
    client: TestClient,
    db_session_isolation: Session,
    variant_label: str,
    canonical_headword: str,
    variant_headword: str,
    norm_headword: str,
) -> None:
    """Verify whitespace-padded and case-variant headwords are rejected after canonical creation."""
    target_path = _find_registered_dictionary_post_path(client)
    if target_path is None:
        pytest.skip(
            "No dictionary POST route registered on FastAPI app; "
            f"checked candidates {DICTIONARY_POST_PATHS!r}"
        )

    canonical_payload: dict[str, Any] = {
        "headword": canonical_headword,
        "norm_headword": norm_headword,
        "definition": "Canonical lexicon entry for variant duplicate check",
        "target_lang": "en",
    }

    create_response = client.post(target_path, json=canonical_payload)
    assert create_response.status_code in {200, 201}, (
        f"Expected 200/201 creating '{canonical_headword}' at '{target_path}', "
        f"got {create_response.status_code}: {create_response.text}"
    )

    before_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE norm_headword = :norm_headword"),
        {"norm_headword": norm_headword},
    ).scalar_one()
    assert before_count == 1

    variant_payload: dict[str, Any] = {
        "headword": variant_headword,
        "norm_headword": norm_headword,
        "definition": "Duplicate variant probe entry",
        "target_lang": "en",
    }

    duplicate_response = client.post(target_path, json=variant_payload)
    assert duplicate_response.status_code in {400, 409, 422}, (
        f"Expected rejection (400/409/422) for variant '{variant_label}' "
        f"({variant_headword!r}) at '{target_path}', got {duplicate_response.status_code}: "
        f"{duplicate_response.text}"
    )

    after_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE norm_headword = :norm_headword"),
        {"norm_headword": norm_headword},
    ).scalar_one()
    assert after_count == 1, (
        f"Variant '{variant_label}' created extra rows for '{norm_headword}': "
        f"expected 1, found {after_count}"
    )
