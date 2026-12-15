import os
import sqlite3
import stat
import sys
from pathlib import Path


def audit_database(db_path_str):
    db_path = Path(db_path_str)
    print("\n" + "=" * 60)
    print(f" DATABASE AUDIT: {db_path.name}")
    print("=" * 60)

    if not db_path.exists():
        print(f"[ERROR] Database file not found at: {db_path.resolve()}")
        return

    # 1. Audit File Attributes, Size, and Permissions
    stat_info = db_path.stat()
    file_size_mb = round(stat_info.st_size / (1024 * 1024), 2)
    mode = stat_info.st_mode

    is_readable = os.access(db_path, os.R_OK)
    is_writable = os.access(db_path, os.W_OK)
    permissions_str = stat.filemode(mode)

    print(f"File Path   : {db_path.resolve()}")
    print(f"Size        : {file_size_mb} MB")
    print(f"Permissions : {permissions_str}")
    print(f"Readable    : {is_readable}")
    print(
        f"Writable    : {is_writable} {'(LOCKED / READ-ONLY RO)' if not is_writable else '(READ-WRITE RW)'}"
    )

    # 2. Inspect SQLite Schema & Tables
    try:
        # Connect using read-only URI mode to safely inspect locked databases without raising locking errors
        conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
        cursor = conn.cursor()

        cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
        tables = cursor.fetchall()
        print(f"\n--- Tables Found ({len(tables)}) ---")

        for table in tables:
            table_name = table[0]
            print(f"\nTable: {table_name}")

            cursor.execute(f"PRAGMA table_info({table_name});")
            columns = cursor.fetchall()
            print("  Columns:")
            for col in columns:
                print(f"    - {col[1]} ({col[2]}) [NotNull: {col[3]}, PK: {col[5]}]")

            cursor.execute(f"SELECT COUNT(*) FROM {table_name};")
            count = cursor.fetchone()[0]
            print(f"  Total Rows: {count}")

            if count > 0:
                cursor.execute(f"SELECT * FROM {table_name} LIMIT 1;")
                sample = cursor.fetchone()
                print(f"  Sample Row: {sample}")

        conn.close()
    except (OSError, sqlite3.Error) as e:
        print(f"[ERROR] Failed to query SQLite database: {e}")


if __name__ == "__main__":
    # Allow passing custom db paths as args, otherwise default to audit key project dbs
    targets = sys.argv[1:] if len(sys.argv) > 1 else ["chuon_nath_fts.db", "corpus.db"]
    for target in targets:
        audit_database(target)
