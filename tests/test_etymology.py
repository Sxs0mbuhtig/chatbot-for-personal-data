import os
import sqlite3
import pytest
from fastapi.testclient import TestClient
from main import app

# Instantiate TestClient explicitly to avoid pytest fixture name collision
# client = TestClient(app)

TEST_DB = "test_km_lexicon.db"


@pytest.fixture(autouse=True)
def setup_test_database():
    """Create a fresh test database with all required tables and foreign keys before each test."""
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)

    conn = sqlite3.connect(TEST_DB)
    cursor = conn.cursor()
    cursor.executescript("""
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS lexicon_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lemma_km TEXT NOT NULL,
            ipa_km TEXT,
            source TEXT
        );

        CREATE TABLE IF NOT EXISTS etymological_roots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lemma_original TEXT NOT NULL,
            transliteration TEXT NOT NULL,
            language_code TEXT NOT NULL,
            gloss_definition TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS etymology_edges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_root_id INTEGER,
            source_lexicon_id INTEGER,
            target_lexicon_id INTEGER NOT NULL,
            relation_type TEXT NOT NULL,
            morphological_note TEXT,
            confidence_score REAL DEFAULT 1.0,
            FOREIGN KEY (source_root_id) REFERENCES etymological_roots(id) ON DELETE CASCADE,
            FOREIGN KEY (source_lexicon_id) REFERENCES lexicon_entries(id) ON DELETE CASCADE,
            FOREIGN KEY (target_lexicon_id) REFERENCES lexicon_entries(id) ON DELETE CASCADE,
            CHECK (
                (source_root_id IS NOT NULL AND source_lexicon_id IS NULL) OR
                (source_root_id IS NULL AND source_lexicon_id IS NOT NULL)
            )
        );

        -- Insert dummy lexicon entries for testing edges
        INSERT INTO lexicon_entries (id, lemma_km, ipa_km, source) VALUES (1, 'ធម៌', 'thɔa', 'sanskrit');
        INSERT INTO lexicon_entries (id, lemma_km, ipa_km, source) VALUES (2, 'ធម្មសាស្ត្រ', 'tham ma saah', 'compound');
    """)
    conn.commit()
    conn.close()

    # Monkeypatch or set environment/router DB path if needed,
    # or pass TEST_DB in tests. For this suite, we mock/patch the db_path variable in the router.
    import routers.etymology as etym_router

    original_db = getattr(etym_router, "DB_PATH", "km_lexicon.db")
    etym_router.DB_PATH = TEST_DB

    yield

    etym_router.DB_PATH = original_db
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)


@pytest.fixture
def client():
    return TestClient(app)


def test_create_etymological_root(client):
    response = client.post(
        "/api/v1/etymology/roots",
        json={
            "lemma_original": "धर्म",
            "transliteration": "dharma",
            "language_code": "sa",
            "gloss_definition": "cosmic order or duty",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert "id" in data
    assert data["id"] == 1


def test_create_etymology_edge_root_to_lexicon(client):
    # First create a root
    root_res = client.post(
        "/api/v1/etymology/roots",
        json={
            "lemma_original": "धर्म",
            "transliteration": "dharma",
            "language_code": "sa",
            "gloss_definition": "law",
        },
    )
    root_id = root_res.json()["id"]

    # Link root to lexicon entry ID 1 (ធម៌)
    edge_res = client.post(
        "/api/v1/etymology/edges",
        json={
            "source_root_id": root_id,
            "source_lexicon_id": None,
            "target_lexicon_id": 1,
            "relation_type": "borrowing",
            "morphological_note": "Sanskrit loanword into Khmer",
            "confidence_score": 0.98,
        },
    )
    assert edge_res.status_code == 201
    assert "id" in edge_res.json()


def test_get_etymology_lineage_recursive(client):
    # 1. Create root (ID 1)
    root_res = client.post(
        "/api/v1/etymology/roots",
        json={
            "lemma_original": "धर्म",
            "transliteration": "dharma",
            "language_code": "sa",
        },
    )
    root_id = root_res.json()["id"]

    # 2. Link root to intermediate lexicon entry ID 1 (ធម៌)
    client.post(
        "/api/v1/etymology/edges",
        json={
            "source_root_id": root_id,
            "source_lexicon_id": None,
            "target_lexicon_id": 1,
            "relation_type": "borrowing",
        },
    )

    # 3. Link lexicon entry ID 1 to compound lexicon entry ID 2 (ធម្មសាស្ត្រ)
    client.post(
        "/api/v1/etymology/edges",
        json={
            "source_root_id": None,
            "source_lexicon_id": 1,
            "target_lexicon_id": 2,
            "relation_type": "compound_component",
        },
    )

    # 4. Query lineage for compound word ID 2
    lineage_res = client.get("/api/v1/etymology/lineage/2")
    assert lineage_res.status_code == 200
    nodes = lineage_res.json()

    # Should trace back through ID 1 to the root
    assert len(nodes) >= 2
    assert nodes[0]["target_lex_id"] == 2
    assert nodes[0]["parent_lex_id"] == 1
    assert nodes[1]["target_lex_id"] == 1
    assert nodes[1]["root_id"] == root_id


def test_create_edge_invalid_confidence_score_high(client):
    """Test etymology edge creation with confidence_score > 1.0 (fails Pydantic validation)."""
    response = client.post(
        "/api/v1/etymology/edges",
        json={
            "target_lexicon_id": 1,
            "source_root_id": 1,
            "relation_type": "borrowing",
            "confidence_score": 1.5,
        },
    )
    assert response.status_code == 422


def test_create_edge_invalid_confidence_score_low(client):
    """Test etymology edge creation with confidence_score < 0.0 (fails Pydantic validation)."""
    response = client.post(
        "/api/v1/etymology/edges",
        json={
            "target_lexicon_id": 1,
            "source_root_id": 1,
            "relation_type": "borrowing",
            "confidence_score": -0.2,
        },
    )
    assert response.status_code == 422


def test_create_edge_missing_target_lexicon_id(client):
    """Test etymology edge creation missing the mandatory target_lexicon_id field."""
    response = client.post(
        "/api/v1/etymology/edges",
        json={
            "source_root_id": 1,
            "relation_type": "borrowing",
            "confidence_score": 1.0,
        },
    )
    assert response.status_code == 422


def test_create_root_missing_language_code(client):
    """Test etymology root creation missing the mandatory language_code field."""
    response = client.post(
        "/api/v1/etymology/roots",
        json={
            "lemma_original": "धर्म",
            "transliteration": "dharma",
            "gloss_definition": "Duty or righteousness",
        },
    )
    assert response.status_code == 422


def test_create_root_missing_lemma_original(client):
    """Test etymology root creation missing the mandatory lemma_original field."""
    response = client.post(
        "/api/v1/etymology/roots",
        json={
            "transliteration": "dharma",
            "language_code": "sa",
            "gloss_definition": "Duty or righteousness",
        },
    )
    assert response.status_code == 422
