from __future__ import annotations

import argparse
import logging
import re
import sqlite3
from contextlib import closing
from typing import Any

logger = logging.getLogger("km_lexicon.metadata_profiler")

_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _quote_identifier(ident: str) -> str:
    """Safely quotes a SQLite identifier using double quotes."""
    escaped = ident.replace('"', '""')
    return f'"{escaped}"'


class DatabaseMetadataProfiler:
    """Inspects SQLite schemas and computes table and column profiling metrics."""

    def __init__(
        self,
        db_path: str = "chuon_nath_fts.db",
        *,
        include_internal: bool = False,
        busy_timeout_ms: int = 5000,
    ) -> None:
        if busy_timeout_ms < 0:
            msg = "busy_timeout_ms must be non-negative"
            raise ValueError(msg)
        self.db_path = db_path
        self.include_internal = include_internal
        self.busy_timeout_ms = busy_timeout_ms

    def inspect_schema(self) -> dict[str, dict[str, Any]]:
        """Inspects tables, column definitions, index counts, and row counts."""
        schema_metadata: dict[str, dict[str, Any]] = {}

        with closing(sqlite3.connect(self.db_path)) as conn:
            conn.execute(f"PRAGMA busy_timeout = {int(self.busy_timeout_ms)}")
            cursor = conn.cursor()

            if self.include_internal:
                cursor.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name",
                )
            else:
                cursor.execute(
                    """
                    SELECT name
                    FROM sqlite_master
                    WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                    ORDER BY name
                    """,
                )
            tables = [str(row[0]) for row in cursor.fetchall()]

            for table in tables:
                quoted_table = _quote_identifier(table)

                cursor.execute(f"PRAGMA table_info({quoted_table})")
                columns = [
                    {
                        "name": col[1],
                        "type": col[2],
                        "notnull": bool(col[3]),
                        "default": col[4],
                    }
                    for col in cursor.fetchall()
                ]

                cursor.execute(f"PRAGMA index_list({quoted_table})")
                index_count = len(cursor.fetchall())

                cursor.execute(f"SELECT COUNT(*) FROM {quoted_table}")
                count_row = cursor.fetchone()
                row_count = int(count_row[0]) if count_row is not None else 0

                schema_metadata[table] = {
                    "row_count": row_count,
                    "column_count": len(columns),
                    "index_count": index_count,
                    "columns": columns,
                }

        logger.info("Inspected %d tables in '%s'.", len(tables), self.db_path)
        return schema_metadata


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect SQLite schema metadata and row counts.",
    )
    parser.add_argument(
        "--db",
        default="chuon_nath_fts.db",
        help="Path to SQLite database file",
    )
    parser.add_argument(
        "--include-internal",
        action="store_true",
        help="Include internal sqlite_* tables in profile output",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    profiler = DatabaseMetadataProfiler(
        db_path=args.db,
        include_internal=args.include_internal,
    )
    metadata = profiler.inspect_schema()
    for table_name, info in metadata.items():
        logger.info(
            "Table: %s | Rows: %d | Columns: %d | Indexes: %d",
            table_name,
            info["row_count"],
            len(info["columns"]),
            info["index_count"],
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
