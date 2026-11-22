# tests/test_predictive_and_etymology.py
import os
import sqlite3
import pytest
from fastapi.testclient import TestClient
from pathlib import Path

from services.predictive_engine import predictive_engine, KhmerPredictiveEngine
from services.composite_etymology_engine import (
    composite_etymology_engine,
    KhmerCompositeEtymologyEngine,
)
from main import app

client = TestClient(app)

# Use an isolated writeable test database path to prevent read-only master collisions
ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_DB = str(ROOT_DIR / "test_predictive_etymology.db")
os.environ["CORPUS_DB_PATH"] = TEST_DB

@pytest.fixture(autouse=True)
def setup_predictive_and_etymology_fixtures():
    """Ensure all test terms required by etymology and search tiers are seeded with the correct headword schema."""
    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass

    conn = sqlite3.connect(TEST_DB)
    cursor = conn.cursor()

    # Provision required relational table matching ecosystem headword schema
    cursor.execute("""
        CREATE TABLE dictionary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            headword TEXT UNIQUE NOT NULL,
            norm_headword TEXT,
            definition TEXT,
            register TEXT,
            ipa_transcription TEXT,
            audio_target TEXT,
            target_lang TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Seed all specific terms evaluated in unit and integration tests
    seed_terms = [
        ('computer', 'កុមព្យូទ័រ', 'km'),
        ('កម្ពុជា', 'Cambodia', 'en'),
        ('លឺ', 'hear', 'en'),
        ('ឮ', 'hear', 'en'),
        ('ងីងើ', 'fidgety', 'en'),
        ('ងី', 'fidget', 'en'),
        ('ងើ', 'rise', 'en'),
        ('ស៊ីញ៉េ', 'sign', 'fr'),
        ('កុំព្យូទ័រ', 'computer', 'en'),
        ('សន្តិភាព', 'peace', 'pali_sanskrit'),
        ('ទឹក', 'water', 'native_km')
    ]

    for headword, translation, lang in seed_terms:
        cursor.execute("""
            INSERT OR IGNORE INTO dictionary (headword, norm_headword, definition, target_lang)
            VALUES (?, ?, ?, ?)
        """, (headword, headword, translation, lang))

    conn.commit()
    conn.close()
    yield

    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass
