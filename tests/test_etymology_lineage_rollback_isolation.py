from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session


def _ensure_seeded_computer_lineage(session: Session) -> int:
    row = (
        session.execute(
            text(
                """
                SELECT id, lineage_path
                FROM etymology_lineage
                WHERE term = :term
                LIMIT 1
                """
            ),
            {"term": "computer"},
        )
        .mappings()
        .one_or_none()
    )
    if row is not None:
        return int(row["id"])

    session.execute(
        text(
            """
            INSERT INTO etymology_lineage (term, lineage_path)
            VALUES (:term, :lineage_path)
            """
        ),
        {"term": "computer", "lineage_path": "root -> computer"},
    )
    created_id = session.execute(
        text("SELECT id FROM etymology_lineage WHERE term = :term LIMIT 1"),
        {"term": "computer"},
    ).scalar_one()
    return int(created_id)


def test_mutate_etymology_lineage_within_isolated_transaction(
    db_session_isolation: Session,
) -> None:
    parent_id = _ensure_seeded_computer_lineage(db_session_isolation)

    initial_path = db_session_isolation.execute(
        text("SELECT lineage_path FROM etymology_lineage WHERE id = :id"),
        {"id": parent_id},
    ).scalar_one()
    assert initial_path == "root -> computer"

    db_session_isolation.execute(
        text(
            """
            UPDATE etymology_lineage
            SET lineage_path = :lineage_path
            WHERE id = :id
            """
        ),
        {
            "id": parent_id,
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
            "parent_id": parent_id,
        },
    )

    updated_path = db_session_isolation.execute(
        text("SELECT lineage_path FROM etymology_lineage WHERE id = :id"),
        {"id": parent_id},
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
    if term == "computer":
        _ensure_seeded_computer_lineage(db_session_isolation)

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
