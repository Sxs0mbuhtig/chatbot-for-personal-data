import aiosqlite
from typing import List, Dict, Any, Optional


async def trace_etymology_lineage(db_path: str, target_id: int) -> List[Dict[str, Any]]:
    query = """
    WITH RECURSIVE etymology_tree(depth, root_id, parent_lex_id, target_lex_id, relation) AS (
        SELECT 
            1, 
            source_root_id, 
            source_lexicon_id, 
            target_lexicon_id, 
            relation_type
        FROM etymology_edges
        WHERE target_lexicon_id = ?

        UNION ALL

        SELECT 
            et.depth + 1, 
            e.source_root_id, 
            e.source_lexicon_id, 
            e.target_lexicon_id, 
            e.relation_type
        FROM etymology_edges e
        JOIN etymology_tree et ON e.target_lexicon_id = et.parent_lex_id
    )
    SELECT depth, root_id, parent_lex_id, target_lex_id, relation FROM etymology_tree;
    """
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, (target_id,)) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def insert_etymological_root(
    db_path: str,
    lemma_original: str,
    transliteration: str,
    language_code: str,
    gloss_definition: Optional[str] = None,
) -> int:
    query = """
    INSERT INTO etymological_roots (lemma_original, transliteration, language_code, gloss_definition)
    VALUES (?, ?, ?, ?)
    """
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            query, (lemma_original, transliteration, language_code, gloss_definition)
        ) as cursor:
            await db.commit()
            return cursor.lastrowid


async def insert_etymology_edge(
    db_path: str,
    source_root_id: Optional[int],
    source_lexicon_id: Optional[int],
    target_lexicon_id: int,
    relation_type: str,
    morphological_note: Optional[str] = None,
    confidence_score: float = 1.0,
) -> int:
    if (source_root_id is not None and source_lexicon_id is not None) or (
        source_root_id is None and source_lexicon_id is None
    ):
        raise ValueError(
            "Exactly one of source_root_id or source_lexicon_id must be provided."
        )

    query = """
    INSERT INTO etymology_edges (
        source_root_id, source_lexicon_id, target_lexicon_id, 
        relation_type, morphological_note, confidence_score
    )
    VALUES (?, ?, ?, ?, ?, ?)
    """
    async with aiosqlite.connect(db_path) as db:
        async with db.execute(
            query,
            (
                source_root_id,
                source_lexicon_id,
                target_lexicon_id,
                relation_type,
                morphological_note,
                confidence_score,
            ),
        ) as cursor:
            await db.commit()
            return cursor.lastrowid
