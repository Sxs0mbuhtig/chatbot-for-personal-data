from __future__ import annotations

import argparse
import logging
import os
import re
import sqlite3
from contextlib import closing

logger = logging.getLogger("km_lexicon.extract_chuon_nath_etymology")

DEFAULT_DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")

_SANSKRIT_ROOT_RE = re.compile(
    r"[\(\[]?\s*(?:សំ\.|សំស្រ្កឹត|សំស្ក្រឹត)\s+([A-Za-zĀāĪīŪūṚṛṜṝḶḷḸḹṂṃḤḥÑñṬṭḌḍṆṇŚśṢṣ\u1780-\u17FF]+)",
)
_PALI_ROOT_RE = re.compile(
    r"[\(\[]?\s*(?:បា\.|បាលី)\s+([A-Za-zĀāĪīŪūṚṛṜṝḶḷḸḹṂṃḤḥÑñṬṭḌḍṆṇŚśṢṣ\u1780-\u17FF]+)",
)


def _extract_candidates(definition: str) -> list[tuple[str, str]]:
    """Extracts `(language_code, root_text)` pairs from a Chuon Nath definition."""
    candidates: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for pattern, lang_code in ((_SANSKRIT_ROOT_RE, "sa"), (_PALI_ROOT_RE, "pi")):
        for match in pattern.finditer(definition):
            root_text = match.group(1).strip()
            key = (lang_code, root_text.lower())
            if root_text and key not in seen:
                seen.add(key)
                candidates.append((lang_code, root_text))

    return candidates


def _ensure_root_id(
    cursor: sqlite3.Cursor,
    cache: dict[tuple[str, str], int],
    root_text: str,
    lang_code: str,
    *,
    dry_run: bool = False,
) -> int | None:
    """Gets or inserts an etymological root and returns its `id`."""
    norm_root = root_text.lower()
    cache_key = (lang_code, norm_root)
    if cache_key in cache:
        return cache[cache_key]

    if dry_run:
        return -1

    cursor.execute(
        """
        INSERT OR IGNORE INTO etymological_roots (
            lemma_original,
            transliteration,
            language_code
        )
        VALUES (?, ?, ?)
        """,
        (root_text, norm_root, lang_code),
    )
    cursor.execute(
        """
        SELECT id
        FROM etymological_roots
        WHERE transliteration = ? AND language_code = ?
        """,
        (norm_root, lang_code),
    )
    row = cursor.fetchone()
    if row is None:
        logger.warning(
            "Could not resolve root_id for transliteration='%s' lang='%s'",
            norm_root,
            lang_code,
        )
        return None

    root_id = int(row[0])
    cache[cache_key] = root_id
    return root_id


def extract_etymologies(
    db_path: str = DEFAULT_DB_PATH,
    *,
    dry_run: bool = False,
) -> int:
    """Extracts Sanskrit/Pali etymological roots from Chuon Nath definitions and links edges."""
    logger.info(
        "Scanning Chuon Nath definitions in %s for Sanskrit/Pali etymological roots (dry_run=%s)...",
        db_path,
        dry_run,
    )

    extracted_count = 0
    root_id_cache: dict[tuple[str, str], int] = {}

    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA busy_timeout = 5000")
        if not dry_run:
            conn.execute("PRAGMA journal_mode = WAL")

        try:
            with conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, definition FROM dictionary WHERE definition IS NOT NULL"
                )
                rows = cursor.fetchall()

                for lex_id, definition in rows:
                    if not isinstance(definition, str) or not definition.strip():
                        continue

                    for lang_code, root_text in _extract_candidates(definition):
                        root_id = _ensure_root_id(
                            cursor,
                            root_id_cache,
                            root_text,
                            lang_code,
                            dry_run=dry_run,
                        )
                        if root_id is None:
                            continue

                        if not dry_run:
                            cursor.execute(
                                """
                                INSERT OR IGNORE INTO etymology_edges (
                                    source_root_id,
                                    target_lexicon_id,
                                    relation_type,
                                    confidence_score
                                )
                                VALUES (?, ?, 'borrowing', 0.95)
                                """,
                                (root_id, lex_id),
                            )

                        extracted_count += 1
        except sqlite3.Error:
            conn.rollback()
            raise

    logger.info(
        "Extracted and linked %d etymological relationships from %s.",
        extracted_count,
        db_path,
    )
    return extracted_count


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract Sanskrit and Pali etymological roots from Chuon Nath entries.",
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help="Path to SQLite database (defaults to DB_PATH env or chuon_nath_fts.db).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scan and count candidate etymology links without writing to the database.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    extract_etymologies(db_path=args.db, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
