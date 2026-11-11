#!/usr/bin/env python3
import argparse
import sqlite3
import sys
from pathlib import Path

DB_PATH = "km_lexicon.db"


def get_connection(db_path: str = DB_PATH):
    """Establish connection and ensure staging table schema exists."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # Auto-initialize table if it doesn't exist yet
    conn.execute("""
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
    """)
    conn.commit()
    return conn


def cmd_inspect(args):
    conn = get_connection(args.db)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, url, retry_count, last_error, updated_at FROM articles WHERE status = 'dead_letter'"
    )
    rows = cursor.fetchall()
    conn.close()

    if not rows:
        print("No items currently residing in the Dead-Letter Queue (DLQ).")
        return

    print(f"{'ID':<6} | {'Retries':<7} | {'Last Updated':<20} | {'URL'}")
    print("-" * 90)
    for row in rows:
        print(f"{row['id']:<6} | {row['retry_count']:<7} | {str(row['updated_at']):<20} | {row['url']}")
        if args.verbose and row['last_error']:
            print(f"       Error Trace: {row['last_error']}")
    print(f"\nTotal quarantined items: {len(rows)}")


def cmd_retry(args):
    conn = get_connection(args.db)
    cursor = conn.cursor()

    if args.all:
        cursor.execute(
            "UPDATE articles SET status = 'pending', retry_count = 0, last_error = NULL WHERE status = 'dead_letter'"
        )
        count = cursor.rowcount
        conn.commit()
        print(f"Successfully re-queued all {count} DLQ items back to 'pending'.")
    elif args.id is not None:
        cursor.execute(
            "UPDATE articles SET status = 'pending', retry_count = 0, last_error = NULL WHERE id = ? AND status = 'dead_letter'",
            (args.id,)
        )
        conn.commit()
        if cursor.rowcount > 0:
            print(f"Successfully re-queued article ID {args.id} back to 'pending'.")
        else:
            print(f"No dead-letter item found with ID {args.id}.")
    else:
        print("Error: Specify either --id <ID> or --all.", file=sys.stderr)
        sys.exit(1)
    conn.close()


def cmd_purge(args):
    conn = get_connection(args.db)
    cursor = conn.cursor()

    if args.all:
        cursor.execute("DELETE FROM articles WHERE status = 'dead_letter'")
        count = cursor.rowcount
        conn.commit()
        print(f"Permanently purged all {count} items from the DLQ.")
    elif args.id is not None:
        cursor.execute("DELETE FROM articles WHERE id = ? AND status = 'dead_letter'", (args.id,))
        conn.commit()
        if cursor.rowcount > 0:
            print(f"Permanently deleted dead-letter item ID {args.id}.")
        else:
            print(f"No dead-letter item found with ID {args.id}.")
    else:
        print("Error: Specify either --id <ID> or --all.", file=sys.stderr)
        sys.exit(1)
    conn.close()


def main():
    parser = argparse.ArgumentParser(description="Manage km_lexicon Dead-Letter Queue (DLQ)")
    parser.add_argument("--db", default=DB_PATH, help="Path to SQLite staging database")
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_inspect = subparsers.add_parser("inspect", help="List all DLQ quarantined items")
    p_inspect.add_argument("-v", "--verbose", action="store_true", help="Display full error tracebacks")

    p_retry = subparsers.add_parser("retry", help="Reset DLQ items back to pending status")
    group_retry = p_retry.add_mutually_exclusive_group(required=True)
    group_retry.add_argument("--id", type=int, help="Specific article ID to retry")
    group_retry.add_argument("--all", action="store_true", help="Retry all DLQ items")

    p_purge = subparsers.add_parser("purge", help="Permanently remove items from the DLQ")
    group_purge = p_purge.add_mutually_exclusive_group(required=True)
    group_purge.add_argument("--id", type=int, help="Specific article ID to purge")
    group_purge.add_argument("--all", action="store_true", help="Purge all DLQ items")

    args = parser.parse_args()

    if args.command == "inspect":
        cmd_inspect(args)
    elif args.command == "retry":
        cmd_retry(args)
    elif args.command == "purge":
        cmd_purge(args)


if __name__ == "__main__":
    main()
