"""Migration script for Phase 2.3: Add IPA and audio columns to dictionary."""

from __future__ import annotations

import argparse
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path

logger = logging.getLogger("km_lexicon.migrate_phonetics")

DEFAULT_DB_PATH = Path(
    os.getenv("PHONETICS_DB_PATH") or os.getenv("DB_PATH") or "chuon_nath_fts.db",
)


def migrate(
    db_path: Path = DEFAULT_DB_PATH,
    *,
    dry_run: bool = False,
) -> bool:
    """Adds ipa_transcription and audio_target columns and index to dictionary."""
    resolved_db = db_path.resolve()
    if not resolved_db.exists():
        logger.error("Database not found at %s", resolved_db)
        return False

    logger.info(
        "Running Phase 2.3 phonetics migration on %s (dry_run=%s)...",
        resolved_db,
        dry_run,
    )

    with closing(sqlite3.connect(str(resolved_db))) as conn:
        conn.execute("PRAGMA busy_timeout = 5000")
        if not dry_run:
            conn.execute("PRAGMA journal_mode = WAL")

        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'dictionary'",
        )
        if cursor.fetchone() is None:
            logger.error("Target table 'dictionary' does not exist in %s", resolved_db)
            return False

        try:
            with conn:
                cursor.execute('PRAGMA table_info("dictionary")')
                columns = {str(row[1]) for row in cursor.fetchall()}

                if "ipa_transcription" not in columns:
                    if not dry_run:
                        cursor.execute(
                            'ALTER TABLE "dictionary" ADD COLUMN ipa_transcription TEXT',
                        )
                    logger.info("Planned/added column: ipa_transcription")
                else:
                    logger.info("Column 'ipa_transcription' already exists.")

                if "audio_target" not in columns:
                    if not dry_run:
                        cursor.execute(
                            'ALTER TABLE "dictionary" ADD COLUMN audio_target TEXT',
                        )
                    logger.info("Planned/added column: audio_target")
                else:
                    logger.info("Column 'audio_target' already exists.")

                if not dry_run:
                    cursor.execute(
                        """
                        CREATE INDEX IF NOT EXISTS idx_dictionary_ipa
                        ON "dictionary" (ipa_transcription)
                        """,
                    )
                logger.info("Ensured index 'idx_dictionary_ipa' exists.")

            logger.info("Migration Phase 2.3 completed successfully.")
            return True
        except (sqlite3.Error, OSError, RuntimeError, ValueError) as err:
            conn.rollback()
            logger.error("Migration failed: %s", err)
            return False


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Phase 2.3 migration: add IPA transcription and audio target columns.",
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to SQLite database (default: chuon_nath_fts.db).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect schema changes without mutating the database.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    return 0 if migrate(db_path=args.db, dry_run=args.dry_run) else 1


if __name__ == "__main__":
    raise SystemExit(main())
