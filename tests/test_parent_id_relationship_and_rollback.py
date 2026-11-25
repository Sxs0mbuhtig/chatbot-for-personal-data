from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session


def _ensure_seeded_parent(session: Session) -> dict:
    row = (
        session.execute(
            text(
                """
                SELECT id, term, lineage_path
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
        return dict(row)

    session.execute(
        text(
            """
            INSERT INTO etymology_lineage (term, lineage_path)
            VALUES (:term, :lineage_path)
            """
        ),
        {"term": "computer", "lineage_path": "root -> computer"},
    )
    created = (
        session.execute(
            text(
                """
                SELECT id, term, lineage_path
                FROM etymology_lineage
                WHERE term = :term
                LIMIT 1
                """
            ),
            {"term": "computer"},
        )
        .mappings()
        .one()
    )
    return dict(created)


def test_etymology_lineage_parent_id_relationship_and_rollback(
    db_session_isolation: Session,
) -> None:
    parent_row = _ensure_seeded_parent(db_session_isolation)
    parent_id = parent_row["id"]
    parent_path = parent_row["lineage_path"]

    db_session_isolation.execute(
        text(
            """
            INSERT INTO etymology_lineage (term, lineage_path, parent_id)
            VALUES (:term, :lineage_path, :parent_id)
            """
        ),
        {
            "term": "microcomputer",
            "lineage_path": f"{parent_path} -> microcomputer",
            "parent_id": parent_id,
        },
    )

    linked_row = (
        db_session_isolation.execute(
            text(
                """
                SELECT
                    child.term AS child_term,
                    child.parent_id AS child_parent_id,
                    child.lineage_path AS child_path,
                    parent.term AS parent_term
                FROM etymology_lineage AS child
                JOIN etymology_lineage AS parent
                  ON child.parent_id = parent.id
                WHERE child.term = :child_term
                """
            ),
            {"child_term": "microcomputer"},
        )
        .mappings()
        .one()
    )

    assert linked_row["child_term"] == "microcomputer"
    assert linked_row["child_parent_id"] == parent_id
    assert linked_row["parent_term"] == "computer"
    assert linked_row["child_path"] == f"{parent_path} -> microcomputer"


@pytest.mark.parametrize(
    ("term", "expected_count"),
    [
        ("microcomputer", 0),
        ("computer", 1),
    ],
    ids=["child_lineage_rolled_back", "seeded_parent_preserved"],
)
def test_etymology_lineage_parent_id_changes_rolled_back(
    db_session_isolation: Session,
    term: str,
    expected_count: int,
) -> None:
    if term == "computer":
        _ensure_seeded_parent(db_session_isolation)

    count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM etymology_lineage WHERE term = :term"),
        {"term": term},
    ).scalar_one()
    assert count == expected_count
