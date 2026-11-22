# tests/test_main_api.py
import os
import sqlite3
import pytest
import fastapi
from fastapi.testclient import TestClient
import main

# Align test database path with main.py to prevent environment divergence
TEST_DB = getattr(main, "DB_PATH", os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db"))

@pytest.fixture(autouse=True)
def setup_test_database_and_mocks(monkeypatch):
    """Automatically provision database tables and seed test entries before every test,
    while mocking external typesense/cognate health checks.
    """
    # Print active test database for clear debugging/auditability
    print(f"\n[TEST_DB_AUDIT] Active test database path: {TEST_DB}")

    conn = sqlite3.connect(TEST_DB)
    cursor = conn.cursor()

    # Drop stale tables to guarantee fresh schema alignment with main.py
    cursor.execute("DROP TABLE IF EXISTS dictionary;")
    cursor.execute("DROP TABLE IF EXISTS etymology_lineage;")

    # Provision required relational tables matching main.py schema expectations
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
        CREATE TABLE etymology_lineage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            term TEXT NOT NULL,
            lineage_path TEXT,
            parent_id INTEGER
        )
    """)

    # Seed baseline entries required by API translation endpoints
    cursor.execute("""
        INSERT OR IGNORE INTO dictionary (id, headword, norm_headword, definition, target_lang)
        VALUES (1, 'computer', 'computer', 'កុមព្យូទ័រ', 'km')
    """)

    conn.commit()
    conn.close()

    # Mock health and search functions across modules
    import sys
    for module_name, module in list(sys.modules.items()):
        if module and hasattr(module, "is_typesense_healthy"):
            monkeypatch.setattr(module, "is_typesense_healthy", lambda: True, raising=False)
        if module and hasattr(module, "search_client"):
            monkeypatch.setattr(module.search_client, "is_healthy", lambda: True, raising=False)
            monkeypatch.setattr(module.search_client, "search", lambda *args, **kwargs: {"found": 1, "hits": [{"english_anchor": "computer", "kh_lemma": "កុមព្យូទ័រ", "th_lemma": "คอมพิวเตอร์"}]}, raising=False)

client = TestClient(main.app)

def test_health_endpoints():
    response = None
    try:
        response = client.get("/health")
    except Exception as e:
        pytest.fail(f"Health endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["regional_cognates"] == "active"
    assert "en" in data["supported_languages"]

    response_z = client.get("/healthz")
    assert response_z.status_code in [200, 503]

def test_root_endpoint():
    response = None
    try:
        response = client.get("/")
    except Exception as e:
        pytest.fail(f"Root endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "<html" in response.text.lower()

def test_translate_endpoint():
    response = None
    try:
        response = client.get("/api/v1/translate?term=computer&target=km")
    except Exception as e:
        pytest.fail(f"Translate endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code == 200
    data = response.json()
    assert data["term"] == "computer"
    assert data["translation"] is not None
    assert data["target_language"] == "km"

def test_regional_cognates_search_endpoint():
    response = None
    try:
        response = client.get("/api/cognates/search?q=computer")
    except Exception as e:
        pytest.fail(f"Cognates search endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code == 200
    data = response.json()
    assert "found" in data
    assert "hits" in data
    assert isinstance(data["hits"], list)

    if data["found"] > 0:
        hit = data["hits"][0]
        assert "english_anchor" in hit
        assert "kh_lemma" in hit
        assert "th_lemma" in hit
