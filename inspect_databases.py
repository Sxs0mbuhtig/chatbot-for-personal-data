# inspect_databases.py
import sqlite3
from pathlib import Path


def inspect_all_local_databases():
    """Scans the current workspace for SQLite database files and prints their schemas."""
    workspace_dir = Path.cwd()
    db_files = list(workspace_dir.glob("**/*.db")) + list(workspace_dir.glob("*.db"))

    # Deduplicate paths while preserving discovery order
    unique_db_paths = sorted(set(db_files))

    if not unique_db_paths:
        print("No SQLite database files (.db) found in the current workspace.")
        return

    print(
        f"Discovered {len(unique_db_paths)} SQLite database file(s) in ecosystem:\n"
        + "=" * 60
    )

    for db_path in unique_db_paths:
        relative_path = (
            db_path.relative_to(workspace_dir)
            if db_path.is_relative_to(workspace_dir)
            else db_path
        )
        print(f"\nDatabase File: {relative_path}")
        print("-" * 60)

        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            cursor = conn.cursor()

            # Retrieve all user tables and views from sqlite_master
            cursor.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name;"
            )
            schema_entries = cursor.fetchall()

            if not schema_entries:
                print("  [Notice] Database file is empty or contains no tables.")
            else:
                for obj_type, name, sql in schema_entries:
                    print(f"  [{obj_type.upper()}] Table Name: '{name}'")
                    if sql:
                        # Indent SQL definition for readability
                        formatted_sql = "\n    ".join(sql.splitlines())
                        print(f"    Definition:\n    {formatted_sql}\n")

            conn.close()
        except (OSError, sqlite3.Error) as err:
            print(f"  [Error] Failed to inspect database: {err}")
        print("=" * 60)


if __name__ == "__main__":
    inspect_all_local_databases()
