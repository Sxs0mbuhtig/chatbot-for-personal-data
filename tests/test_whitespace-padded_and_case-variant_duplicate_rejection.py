from __future__ import annotations

import time
from typing import Any

import pytest
from conftest import close_staged_session, ensure_writable_session
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.route_discovery_helpers import _find_registered_dictionary_post_path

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


def _post_with_lock_retry(
    client: TestClient,
    path: str,
    payload: dict[str, Any],
    max_attempts: int = 7,
):
    """Execute POST request, retrying with backoff if SQLite reports a lock or busy error."""
    response = None
    for attempt in range(max_attempts):
        response = client.post(path, json=payload)
        if response.status_code != 500:
            return response
        text_body = response.text.lower()
        is_sqlite_lock = (
            "database is locked" in text_body
            or "database table is locked" in text_body
            or "readonly database" in text_body
        )
        if not is_sqlite_lock or attempt == max_attempts - 1:
            return response
        time.sleep(0.05 * (2 ** min(attempt, 3)))
    return response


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
            db_session.commit()
            return
        except OperationalError:
            try:
                db_session.rollback()
            except (RuntimeError, ValueError, OSError) as exc:
                _ = exc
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
    monkeypatch: pytest.MonkeyPatch,
    variant_label: str,
    canonical_headword: str,
    variant_headword: str,
    norm_headword: str,
) -> None:
    """Verify whitespace-padded and case-variant headwords are rejected after canonical creation."""
    active_session, owns_session = ensure_writable_session(
        db_session_isolation,
        monkeypatch,
        tag=f"duplicates_{variant_label}",
        force_stage=True,
    )

    try:
        target_path = _find_registered_dictionary_post_path(client)
        if target_path is None:
            pytest.skip(
                "No dictionary POST route registered on FastAPI app; "
                f"checked candidates {DICTIONARY_POST_PATHS!r}"
            )

        _cleanup_probe_rows(active_session, canonical_headword, norm_headword)

        canonical_payload: dict[str, Any] = {
            "headword": canonical_headword,
            "norm_headword": norm_headword,
            "definition": "Canonical lexicon entry for variant duplicate check",
            "target_lang": "en",
        }

        create_response = _post_with_lock_retry(client, target_path, canonical_payload)
        assert create_response is not None
        assert create_response.status_code in {200, 201}, (
            f"Expected 200/201 creating '{canonical_headword}' at '{target_path}', "
            f"got {create_response.status_code}: {create_response.text}"
        )

        before_count = active_session.execute(
            text(
                "SELECT COUNT(*) FROM dictionary WHERE norm_headword = :norm_headword"
            ),
            {"norm_headword": norm_headword},
        ).scalar_one()
        assert before_count == 1

        variant_payload: dict[str, Any] = {
            "headword": variant_headword,
            "norm_headword": norm_headword,
            "definition": "Duplicate variant probe entry",
            "target_lang": "en",
        }

        duplicate_response = _post_with_lock_retry(client, target_path, variant_payload)
        assert duplicate_response is not None
        assert duplicate_response.status_code in {400, 409, 422}, (
            f"Expected rejection (400/409/422) for variant '{variant_label}' "
            f"({variant_headword!r}) at '{target_path}', got {duplicate_response.status_code}: "
            f"{duplicate_response.text}"
        )

        after_count = active_session.execute(
            text(
                "SELECT COUNT(*) FROM dictionary WHERE norm_headword = :norm_headword"
            ),
            {"norm_headword": norm_headword},
        ).scalar_one()
        assert after_count == 1, (
            f"Variant '{variant_label}' created extra rows for '{norm_headword}': "
            f"expected 1, found {after_count}"
        )
    finally:
        _cleanup_probe_rows(active_session, canonical_headword, norm_headword)
        close_staged_session(active_session, owns_session)
