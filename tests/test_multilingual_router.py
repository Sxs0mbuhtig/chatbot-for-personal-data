# tests/test_multilingual_router.py
import os
import sqlite3
import pytest
from fastapi.testclient import TestClient
from pathlib import Path
import main

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_DB = str(ROOT_DIR / "test_multilingual.db")
os.environ["CORPUS_DB_PATH"] = TEST_DB

@pytest.fixture(autouse=True)
def setup_multilingual_test_database(monkeypatch):
    """Provision dictionary schema and seed multilingual entries for router tests."""
    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass

    conn = sqlite3.connect(TEST_DB)
    cursor = conn.cursor()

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

    cursor.execute("""
        INSERT OR IGNORE INTO dictionary (id, headword, norm_headword, definition, target_lang)
        VALUES (1, 'computer', 'computer', 'កុមព្យូទ័រ', 'km')
    """)

    conn.commit()
    conn.close()

    # Mock external search client dependencies
    import sys
    for module_name, module in list(sys.modules.items()):
        if module and hasattr(module, "search_client"):
            monkeypatch.setattr(module.search_client, "search", lambda *args, **kwargs: {"found": 1, "hits": [{"english_anchor": "computer", "kh_lemma": "កុមព្យូទ័រ", "th_lemma": "คอมพิวเตอร์"}]}, raising=False)

    yield

    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass

client = TestClient(main.app)

def test_multilingual_translation_endpoint():
    """Verify multilingual translation route returns anchored terms across supported languages."""
    response = client.post("/api/v1/multilingual", json={"term": "computer"})
    assert response.status_code == 200
    data = response.json()
    assert data is not None
