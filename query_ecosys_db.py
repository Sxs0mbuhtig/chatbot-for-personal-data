import os
import sqlite3

databases = ["corpus.db", "chuon_nath_fts.db", "lexicon.db", "km_lexicon.db"]

for db in databases:
    if os.path.exists(db):
        print(f"--- Inspecting {db} ---")
        try:
            conn = sqlite3.connect(db)
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = cursor.fetchall()
            print("Tables found:", [t[0] for t in tables])
            conn.close()
        except (OSError, sqlite3.Error) as e:
            print(f"Error reading {db}: {e}")
