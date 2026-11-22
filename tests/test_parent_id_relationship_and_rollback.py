from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session


def test_etymology_lineage_parent_id_relationship_and_rollback(
    db_session_isolation: Session,
) -> None:
    # Locate the baseline seeded lineage row ('computer')
    parent_row = db_session_isolation.execute(
        text("SELECT id, term, lineage_path FROM etymology_lineage WHERE term = :term"),
        {"term": "computer"},
    ).mappings().one()
    parent_id = parent_row["id"]

    # Insert a child lineage row referencing parent_id
    db_session_isolation.execute(
        text(
            """
            INSERT INTO etymology_lineage (term, lineage_path, parent_id)
            VALUES (:term, :lineage_path, :parent_id)
            """
        ),
        {
            "term": "microcomputer",
            "lineage_path": f"{parent_row['lineage_path']} -> microcomputer",
            "parent_id": parent_id,
        },
    )

    # Verify parent_id linkage via self-join inside the active transaction
    linked_row = db_session_isolation.execute(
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
    ).mappings().one()

    assert linked_row["child_term"] == "microcomputer"
    assert linked_row["child_parent_id"] == parent_id
    assert linked_row["parent_term"] == "computer"
    assert linked_row["child_path"] == "root -> computer -> microcomputer"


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
    count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM etymology_lineage WHERE term = :term"),
        {"term": term},
    ).scalar_one()
    assert count == expected_count
