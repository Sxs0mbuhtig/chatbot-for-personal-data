from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from conftest import (
    close_staged_session,
    ensure_lexicon_schema,
    ensure_writable_session,
    extract_sqlite_db_file,
)


def _resolve_parent_link_column(session: Session) -> str:
    """Ensure `etymology_lineage` and parent column exist and return the link column name."""
    db_file = extract_sqlite_db_file(session)
    if db_file:
        ensure_lexicon_schema(db_file, seed_baseline=True)
    else:
        session.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS etymology_lineage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    term TEXT UNIQUE,
                    lineage_path TEXT
                )
                """
            )
        )

    rows = session.execute(text("PRAGMA table_info(dictionary)")).mappings().all()
    existing_cols = {str(row["name"]) for row in rows if row.get("name")}
    for candidate in ("etymology_parent_id", "parent_id", "lineage_id"):
        if candidate in existing_cols:
            return candidate

    session.execute(
        text("ALTER TABLE dictionary ADD COLUMN etymology_parent_id INTEGER")
    )
    return "etymology_parent_id"


def test_dictionary_etymology_parent_id_link_and_rollback(
    db_session_isolation: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    active_session, owns_session = ensure_writable_session(
        db_session_isolation,
        monkeypatch,
        tag="etymology_parent_link",
        seed_baseline=True,
    )

    try:
        parent_col = _resolve_parent_link_column(active_session)

        active_session.execute(
            text(
                """
                INSERT OR IGNORE INTO etymology_lineage (term, lineage_path)
                VALUES (:term, :lineage_path)
                """
            ),
            {"term": "computer", "lineage_path": "root -> computer"},
        )
        lineage_row = (
            active_session.execute(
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
        active_session.execute(
            text(
                f"""
                INSERT INTO dictionary (
                    headword,
                    norm_headword,
                    definition,
                    target_lang,
                    {parent_col}
                )
                VALUES (
                    :headword,
                    :norm_headword,
                    :definition,
                    :target_lang,
                    :parent_id_val
                )
                """
            ),
            {
                "headword": probe_headword,
                "norm_headword": probe_headword,
                "definition": "Entry linked to etymology_lineage parent node",
                "target_lang": "en",
                "parent_id_val": parent_lineage_id,
            },
        )

        joined_row = (
            active_session.execute(
                text(
                    f"""
                    SELECT
                        d.headword,
                        d.{parent_col} AS linked_parent_id,
                        el.id AS lineage_id,
                        el.term AS lineage_term,
                        el.lineage_path
                    FROM dictionary AS d
                    JOIN etymology_lineage AS el
                      ON d.{parent_col} = el.id
                    WHERE d.norm_headword = :norm_headword
                    """
                ),
                {"norm_headword": probe_headword},
            )
            .mappings()
            .one()
        )

        assert joined_row["headword"] == probe_headword
        assert joined_row["linked_parent_id"] == parent_lineage_id
        assert joined_row["lineage_id"] == parent_lineage_id
        assert joined_row["lineage_term"] == "computer"
        assert joined_row["lineage_path"] == expected_lineage_path
    finally:
        close_staged_session(active_session, owns_session)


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
