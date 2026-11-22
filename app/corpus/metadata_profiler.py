#!/usr/bin/env python3
import sqlite3
import logging
from pathlib import Path
from typing import Dict, Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.metadata_profiler")

class DatabaseMetadataProfiler:
    """Inspects SQLite schemas and computes column profiling metrics."""

    def __init__(self, db_path: str = "chuon_nath_fts.db"):
        self.db_path = db_path

    def inspect_schema(self) -> Dict[str, Any]:
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = [row[0] for row in cursor.fetchall()]

        schema_metadata = {}
        for table in tables:
            cursor.execute(f"PRAGMA table_info({table});")
            columns = [{"name": col[1], "type": col[2], "notnull": col[3], "default": col[4]} for col in cursor.fetchall()]

            cursor.execute(f"SELECT COUNT(*) FROM {table};")
            row_count = cursor.fetchone()[0]

            schema_metadata[table] = {
                "row_count": row_count,
                "columns": columns
            }

        conn.close()
        logger.info(f"Inspected {len(tables)} tables in '{self.db_path}'.")
        return schema_metadata

if __name__ == "__main__":
    profiler = DatabaseMetadataProfiler()
    metadata = profiler.inspect_schema()
    for t, info in metadata.items():
        print(f"Table: {t} | Rows: {info['row_count']} | Columns: {len(info['columns'])}")
