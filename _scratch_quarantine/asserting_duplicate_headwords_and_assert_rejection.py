from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from conftest import assert_non_empty_string_outcome


@pytest.mark.parametrize(
    ("headword", "definition", "target_lang"),
    [
        ("lexicon_probe_km", "សាកល្បងវចនានុក្រម", "km"),
        ("lexicon_probe_en", "Lexicon probe entry", "en"),
    ],
    ids=["khmer_entry", "english_entry"],
)
def test_create_dictionary_entry_and_reject_duplicate_headword(
    client: TestClient,
    db_session_isolation: Session,
    headword: str,
    definition: str,
    target_lang: str,
) -> None:
    payload: dict[str, Any] = {
        "headword": headword,
        "norm_headword": headword.strip().lower(),
        "definition": definition,
        "target_lang": target_lang,
    }

    # 1. Create the initial dictionary entry
    first_response = client.post("/dictionary", json=payload)
    assert first_response.status_code in {200, 201}, (
        f"Expected 200/201 creating '{headword}', got {first_response.status_code}: "
        f"{first_response.text}"
    )

    first_body: dict[str, Any] = first_response.json()
    if "outcome" in first_body:
        assert_non_empty_string_outcome(
            first_body,
            fixture_name=f"POST /dictionary [{headword}]",
        )

    # Confirm the row exists inside the isolated test transaction
    row_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE headword = :headword"),
        {"headword": headword},
    ).scalar_one()
    assert row_count == 1

    # 2. Attempt to create a second entry with the duplicate headword
    duplicate_response = client.post("/dictionary", json=payload)
    assert duplicate_response.status_code in {400, 409, 422}, (
        f"Expected duplicate rejection status (400/409/422) for '{headword}', "
        f"got {duplicate_response.status_code}: {duplicate_response.text}"
    )

    # Confirm no extra duplicate row was inserted into the table
    after_dup_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE headword = :headword"),
        {"headword": headword},
    ).scalar_one()
    assert after_dup_count == 1
