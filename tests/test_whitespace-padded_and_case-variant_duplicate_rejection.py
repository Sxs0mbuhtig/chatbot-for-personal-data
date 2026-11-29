# tests/test_whitespace-padded_and_case-variant_duplicate_rejection.py
from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.route_discovery_helpers import (
    _find_registered_dictionary_post_path,
    _find_registered_dictionary_search_path,
    _get_extracted_reason_enums,
)

DICTIONARY_POST_PATHS: tuple[str, ...] = ("/api/v1/dictionary", "/dictionary")

VARIANT_DUPLICATE_CASES: list[tuple[str, str, str, str]] = [
    (
        "leading_trailing_spaces",
        "lexicon_variant_probe_sp",
        "  lexicon_variant_probe_sp  ",
        "lexicon_variant_probe_sp",
    ),
    (
        "tab_and_newline_padded",
        "lexicon_variant_probe_tn",
        "\tlexicon_variant_probe_tn\n",
        "lexicon_variant_probe_tn",
    ),
    (
        "uppercase_headword",
        "lexicon_case_probe_up",
        "LEXICON_CASE_PROBE_UP",
        "lexicon_case_probe_up",
    ),
    (
        "mixed_case_and_padded",
        "lexicon_case_probe_mx",
        "  Lexicon_Case_Probe_Mx \r\n",
        "lexicon_case_probe_mx",
    ),
]


def _cleanup_probe_rows(db_session: Session, headword: str, norm_headword: str) -> None:
    """Best-effort post-test cleanup with retry on transient SQLite locks."""
    for attempt in range(6):
        try:
            db_session.execute(
                text(
                    "DELETE FROM dictionary "
                    "WHERE LOWER(TRIM(headword)) = LOWER(TRIM(:hw)) "
                    "OR LOWER(TRIM(COALESCE(norm_headword, ''))) = LOWER(TRIM(:nhw))"
                ),
                {"hw": headword, "nhw": norm_headword},
            )
            db_session.flush()
            return
        except OperationalError:
            try:
                db_session.rollback()
            except Exception:
                pass
            if attempt < 5:
                time.sleep(0.05 * (attempt + 1))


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

    try:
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
    finally:
        _cleanup_probe_rows(db_session_isolation, canonical_headword, norm_headword)
