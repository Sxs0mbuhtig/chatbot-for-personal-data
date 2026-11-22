#!/usr/bin/env python3
import sqlite3
import logging
import sys
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.migration")

DB_PATH = "chuon_nath_fts.db"

# Sample initial dataset for seeding (or load from JSON/Multilingual service)
INITIAL_COGANTES = [
    ("computer", "កុំព្យូទ័រ", "คอมพิวเตอร์", "ຄອມພິວເຕີ", "máy tính", "loanword", 1.0),
    ("telephone", "ទូរស័ព្ទ", "โทรศัพท์", "ໂທລະສັບ", "điện thoại", "loanword", 1.0),
    ("hospital", "មន្ទីរពេទ្យ", "โรงพยาบาล", "ໂຮງໝໍ", "bệnh viện", "calque", 0.9),
    ("market", "ផ្សារ", "ตลาด", "ຕະຫຼາດ", "chợ", "inherited", 0.95),
]


def run_migration(db_path: str = DB_PATH):
    if not Path(db_path).exists():
        logger.warning(f"Database '{db_path}' not found. A new database file will be initialized.")

    conn = sqlite3.connect(db_path)
    configure_sync_sqlite_connection(conn)

    try:
        logger.info("Step 1: Applying regional_cognates table schema...")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS regional_cognates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                english_anchor TEXT NOT NULL,
                kh_lemma TEXT,
                th_lemma TEXT,
                lo_lemma TEXT,
                vi_lemma TEXT,
                cognate_type TEXT CHECK(cognate_type IN ('loanword', 'inherited', 'calque', 'semantic_parallel')),
                confidence_score REAL DEFAULT 1.0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        logger.info("Step 2: Creating performance indexes...")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_regional_anchor ON regional_cognates(LOWER(english_anchor))")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_regional_kh ON regional_cognates(kh_lemma)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_regional_th ON regional_cognates(th_lemma)")

        logger.info("Step 3: Seeding initial regional cognate batch...")
        cursor.executemany("""
            INSERT OR IGNORE INTO regional_cognates
            (english_anchor, kh_lemma, th_lemma, lo_lemma, vi_lemma, cognate_type, confidence_score)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, INITIAL_COGANTES)

        conn.commit()
        logger.info(f"Migration completed successfully. Inserted/verified rows in '{db_path}'.")

    except Exception as e:
        conn.rollback()
        logger.error(f"Migration failed, transaction rolled back: {e}")
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    run_migration()
