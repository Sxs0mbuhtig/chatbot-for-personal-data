from __future__ import annotations

import argparse
import logging
import os
import sqlite3
from contextlib import closing

logger = logging.getLogger("km_lexicon.dlq_manager")

DB_PATH = os.getenv("DLQ_DB_PATH", "km_lexicon.db")


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    """Establish connection, apply SQLite pragmas, and ensure staging schema exists."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT UNIQUE NOT NULL,
            content_hash TEXT UNIQUE NOT NULL,
            title TEXT,
            author TEXT,
            published_date TEXT,
            raw_text TEXT,
            sanitized_text TEXT,
            status TEXT DEFAULT 'pending',
            retry_count INTEGER DEFAULT 0,
            last_error TEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """,
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_articles_status ON articles (status)",
    )
    conn.commit()
    return conn


def fetch_dlq_items(db_path: str = DB_PATH) -> list[sqlite3.Row]:
    """Return all rows currently quarantined in the Dead-Letter Queue."""
    with closing(get_connection(db_path)) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, url, retry_count, last_error, updated_at
            FROM articles
            WHERE status = 'dead_letter'
            ORDER BY id ASC
            """,
        )
        return cursor.fetchall()


def retry_dlq_items(
    db_path: str = DB_PATH,
    *,
    article_id: int | None = None,
    retry_all: bool = False,
) -> int:
    """Reset dead-letter items back to 'pending'. Returns number of updated rows."""
    if not retry_all and article_id is None:
        msg = "Specify either article_id or retry_all=True."
        raise ValueError(msg)

    with closing(get_connection(db_path)) as conn:
        try:
            with conn:
                cursor = conn.cursor()
                if retry_all:
                    cursor.execute(
                        """
                        UPDATE articles
                        SET status = 'pending',
                            retry_count = 0,
                            last_error = NULL,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE status = 'dead_letter'
                        """,
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE articles
                        SET status = 'pending',
                            retry_count = 0,
                            last_error = NULL,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = ? AND status = 'dead_letter'
                        """,
                        (article_id,),
                    )
                return int(cursor.rowcount)
        except sqlite3.Error:
            conn.rollback()
            raise


def purge_dlq_items(
    db_path: str = DB_PATH,
    *,
    article_id: int | None = None,
    purge_all: bool = False,
) -> int:
    """Permanently delete dead-letter items. Returns number of deleted rows."""
    if not purge_all and article_id is None:
        msg = "Specify either article_id or purge_all=True."
        raise ValueError(msg)

    with closing(get_connection(db_path)) as conn:
        try:
            with conn:
                cursor = conn.cursor()
                if purge_all:
                    cursor.execute("DELETE FROM articles WHERE status = 'dead_letter'")
                else:
                    cursor.execute(
                        "DELETE FROM articles WHERE id = ? AND status = 'dead_letter'",
                        (article_id,),
                    )
                return int(cursor.rowcount)
        except sqlite3.Error:
            conn.rollback()
            raise


def cmd_inspect(args: argparse.Namespace) -> int:
    rows = fetch_dlq_items(args.db)
    if not rows:
        logger.info("No items currently residing in the Dead-Letter Queue (DLQ).")
        return 0

    logger.info("%-6s | %-7s | %-20s | %s", "ID", "Retries", "Last Updated", "URL")
    logger.info("-" * 90)
    for row in rows:
        logger.info(
            "%-6s | %-7s | %-20s | %s",
            row["id"],
            row["retry_count"],
            str(row["updated_at"]),
            row["url"],
        )
        if args.verbose and row["last_error"]:
            logger.info("       Error Trace: %s", row["last_error"])

    logger.info("\nTotal quarantined items: %d", len(rows))
    return 0


def cmd_retry(args: argparse.Namespace) -> int:
    if not args.all and args.id is None:
        logger.error("Error: Specify either --id <ID> or --all.")
        return 1

    count = retry_dlq_items(args.db, article_id=args.id, retry_all=args.all)
    if args.all:
        logger.info("Successfully re-queued all %d DLQ items back to 'pending'.", count)
    elif count > 0:
        logger.info("Successfully re-queued article ID %d back to 'pending'.", args.id)
    else:
        logger.info("No dead-letter item found with ID %d.", args.id)
    return 0


def cmd_purge(args: argparse.Namespace) -> int:
    if not args.all and args.id is None:
        logger.error("Error: Specify either --id <ID> or --all.")
        return 1

    count = purge_dlq_items(args.db, article_id=args.id, purge_all=args.all)
    if args.all:
        logger.info("Permanently purged all %d items from the DLQ.", count)
    elif count > 0:
        logger.info("Permanently deleted dead-letter item ID %d.", args.id)
    else:
        logger.info("No dead-letter item found with ID %d.", args.id)
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Manage km_lexicon Dead-Letter Queue (DLQ)"
    )
    parser.add_argument("--db", default=DB_PATH, help="Path to SQLite staging database")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_inspect = subparsers.add_parser("inspect", help="List all DLQ quarantined items")
    p_inspect.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Display full error tracebacks",
    )

    p_retry = subparsers.add_parser(
        "retry", help="Reset DLQ items back to pending status"
    )
    group_retry = p_retry.add_mutually_exclusive_group(required=True)
    group_retry.add_argument("--id", type=int, help="Specific article ID to retry")
    group_retry.add_argument("--all", action="store_true", help="Retry all DLQ items")

    p_purge = subparsers.add_parser(
        "purge", help="Permanently remove items from the DLQ"
    )
    group_purge = p_purge.add_mutually_exclusive_group(required=True)
    group_purge.add_argument("--id", type=int, help="Specific article ID to purge")
    group_purge.add_argument("--all", action="store_true", help="Purge all DLQ items")

    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)

    if args.command == "inspect":
        return cmd_inspect(args)
    if args.command == "retry":
        return cmd_retry(args)
    if args.command == "purge":
        return cmd_purge(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
