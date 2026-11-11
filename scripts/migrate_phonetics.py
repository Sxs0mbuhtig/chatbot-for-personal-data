#!/usr/bin/env python3
"""
Migration script for Phase 2.3: Add IPA transcription and audio target columns to dictionary table in chuon_nath_fts.db.
"""
import sqlite3
import sys
from pathlib import Path

DB_PATH = Path("chuon_nath_fts.db")

def migrate():
    if not DB_PATH.exists():
        print(f"Error: Database not found at {DB_PATH}", file=sys.stderr)
        sys.exit(1)

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    try:
        # Check existing columns in dictionary table
        cursor.execute("PRAGMA table_info(dictionary);")
        columns = [row[1] for row in cursor.fetchall()]

        # Add ipa_transcription if missing
        if "ipa_transcription" not in columns:
            cursor.execute("ALTER TABLE dictionary ADD COLUMN ipa_transcription TEXT;")
            print("Added column: ipa_transcription")
        else:
            print("Column 'ipa_transcription' already exists.")

        # Add audio_target if missing
        if "audio_target" not in columns:
            cursor.execute("ALTER TABLE dictionary ADD COLUMN audio_target TEXT;")
            print("Added column: audio_target")
        else:
            print("Column 'audio_target' already exists.")

        # Create index for fast phonetic lookups
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_dictionary_ipa ON dictionary(ipa_transcription);")
        print("Ensured index 'idx_dictionary_ipa' exists.")

        conn.commit()
        print("Migration Phase 2.3 completed successfully.")
    except Exception as e:
        conn.rollback()
        print(f"Migration failed: {e}", file=sys.stderr)
        sys.exit(1)
    finally:
        conn.close()

if __name__ == "__main__":
    migrate()
