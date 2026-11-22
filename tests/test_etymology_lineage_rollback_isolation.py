from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session


def test_mutate_etymology_lineage_within_isolated_transaction(
    db_session_isolation: Session,
) -> None:
    # Confirm baseline seeded lineage row exists
    initial_path = db_session_isolation.execute(
        text("SELECT lineage_path FROM etymology_lineage WHERE term = :term"),
        {"term": "computer"},
    ).scalar_one()
    assert initial_path == "root -> computer"

    # Update seeded row and insert an extra lineage row inside this test transaction
    db_session_isolation.execute(
        text(
            """
            UPDATE etymology_lineage
            SET lineage_path = :lineage_path
            WHERE term = :term
            """
        ),
        {
            "term": "computer",
            "lineage_path": "root -> loan -> computer",
        },
    )
    db_session_isolation.execute(
        text(
            """
            INSERT INTO etymology_lineage (term, lineage_path, parent_id)
            VALUES (:term, :lineage_path, :parent_id)
            """
        ),
        {
            "term": "chrome",
            "lineage_path": "root -> chrome",
            "parent_id": 1,
        },
    )

    updated_path = db_session_isolation.execute(
        text("SELECT lineage_path FROM etymology_lineage WHERE term = :term"),
        {"term": "computer"},
    ).scalar_one()
    assert updated_path == "root -> loan -> computer"

    probe_count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM etymology_lineage WHERE term = :term"),
        {"term": "chrome"},
    ).scalar_one()
    assert probe_count == 1


@pytest.mark.parametrize(
    ("term", "expected_count", "expected_path"),
    [
        ("chrome", 0, None),
        ("computer", 1, "root -> computer"),
    ],
    ids=["inserted_term_rolled_back", "seeded_term_restored"],
)
def test_etymology_lineage_rolled_back_after_previous_test(
    db_session_isolation: Session,
    term: str,
    expected_count: int,
    expected_path: str | None,
) -> None:
    count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM etymology_lineage WHERE term = :term"),
        {"term": term},
    ).scalar_one()
    assert count == expected_count

    if expected_path is not None:
        actual_path = db_session_isolation.execute(
            text("SELECT lineage_path FROM etymology_lineage WHERE term = :term"),
            {"term": term},
        ).scalar_one()
        assert actual_path == expected_path
