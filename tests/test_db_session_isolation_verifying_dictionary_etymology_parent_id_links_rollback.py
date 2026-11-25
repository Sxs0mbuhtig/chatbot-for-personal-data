from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session


def test_dictionary_etymology_parent_id_link_and_rollback(
    db_session_isolation: Session,
) -> None:
    lineage_row = (
        db_session_isolation.execute(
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

    if lineage_row is None:
        db_session_isolation.execute(
            text(
                """
                INSERT INTO etymology_lineage (term, lineage_path)
                VALUES (:term, :lineage_path)
                """
            ),
            {"term": "computer", "lineage_path": "root -> computer"},
        )
        lineage_row = (
            db_session_isolation.execute(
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

    parent_lineage_id = lineage_row["id"]
    expected_lineage_path = lineage_row["lineage_path"]

    probe_headword = "lexicon_parent_id_probe"
    db_session_isolation.execute(
        text(
            """
            INSERT INTO dictionary (
                headword,
                norm_headword,
                definition,
                target_lang,
                etymology_parent_id
            )
            VALUES (
                :headword,
                :norm_headword,
                :definition,
                :target_lang,
                :etymology_parent_id
            )
            """
        ),
        {
            "headword": probe_headword,
            "norm_headword": probe_headword,
            "definition": "Entry linked to etymology_lineage parent node",
            "target_lang": "en",
            "etymology_parent_id": parent_lineage_id,
        },
    )

    joined_row = (
        db_session_isolation.execute(
            text(
                """
                SELECT
                    d.headword,
                    d.etymology_parent_id,
                    el.id AS lineage_id,
                    el.term AS lineage_term,
                    el.lineage_path
                FROM dictionary AS d
                JOIN etymology_lineage AS el
                  ON d.etymology_parent_id = el.id
                WHERE d.norm_headword = :norm_headword
                """
            ),
            {"norm_headword": probe_headword},
        )
        .mappings()
        .one()
    )

    assert joined_row["headword"] == probe_headword
    assert joined_row["etymology_parent_id"] == parent_lineage_id
    assert joined_row["lineage_id"] == parent_lineage_id
    assert joined_row["lineage_term"] == "computer"
    assert joined_row["lineage_path"] == expected_lineage_path


@pytest.mark.parametrize(
    ("norm_headword", "expected_count"),
    [
        ("lexicon_parent_id_probe", 0),
        ("computer", 1),
    ],
    ids=["probe_entry_rolled_back", "seeded_computer_entry_preserved"],
)
def test_dictionary_etymology_parent_id_changes_rolled_back(
    db_session_isolation: Session,
    norm_headword: str,
    expected_count: int,
) -> None:
    count = db_session_isolation.execute(
        text("SELECT COUNT(*) FROM dictionary WHERE norm_headword = :norm_headword"),
        {"norm_headword": norm_headword},
    ).scalar_one()
    assert count == expected_count
