import os
import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from main import app

TEST_DB = "test_km_lexicon.db"


def _unwrap_payload(payload: Any) -> Any:
    """Unwrap response envelopes such as {'data': {...}} while remaining idempotent."""
    current = payload
    for _ in range(4):
        if (
            isinstance(current, dict)
            and "data" in current
            and current["data"] is not None
        ):
            current = current["data"]
        else:
            break
    return current


def _extract_id(payload: Any) -> Any:
    """Extract 'id' from either a direct dict or an envelope-wrapped dict."""
    unwrapped = _unwrap_payload(payload)
    if isinstance(unwrapped, dict) and "id" in unwrapped:
        return unwrapped["id"]
    if isinstance(payload, dict) and "id" in payload:
        return payload["id"]
    raise KeyError(f"'id' not found in response payload: {payload!r}")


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

    import routers.etymology as etym_router

    original_db = getattr(etym_router, "DB_PATH", "km_lexicon.db")
    etym_router.DB_PATH = TEST_DB

    yield

    etym_router.DB_PATH = original_db
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)


@pytest.fixture
def client() -> TestClient:
    """Provide a TestClient bound to the FastAPI app."""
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
    unwrapped = _unwrap_payload(response.json())
    assert isinstance(unwrapped, dict)
    assert "id" in unwrapped
    assert unwrapped["id"] == 1


def test_create_etymology_edge_root_to_lexicon(client):
    root_res = client.post(
        "/api/v1/etymology/roots",
        json={
            "lemma_original": "धर्म",
            "transliteration": "dharma",
            "language_code": "sa",
            "gloss_definition": "law",
        },
    )
    assert root_res.status_code == 201
    root_id = _extract_id(root_res.json())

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
    unwrapped_edge = _unwrap_payload(edge_res.json())
    assert isinstance(unwrapped_edge, dict)
    assert "id" in unwrapped_edge


def test_get_etymology_lineage_recursive(client):
    root_res = client.post(
        "/api/v1/etymology/roots",
        json={
            "lemma_original": "धर्म",
            "transliteration": "dharma",
            "language_code": "sa",
        },
    )
    assert root_res.status_code == 201
    root_id = _extract_id(root_res.json())

    edge1_res = client.post(
        "/api/v1/etymology/edges",
        json={
            "source_root_id": root_id,
            "source_lexicon_id": None,
            "target_lexicon_id": 1,
            "relation_type": "borrowing",
        },
    )
    assert edge1_res.status_code == 201

    edge2_res = client.post(
        "/api/v1/etymology/edges",
        json={
            "source_root_id": None,
            "source_lexicon_id": 1,
            "target_lexicon_id": 2,
            "relation_type": "compound_component",
        },
    )
    assert edge2_res.status_code == 201

    lineage_res = client.get("/api/v1/etymology/lineage/2")
    assert lineage_res.status_code == 200
    unwrapped_lineage = _unwrap_payload(lineage_res.json())
    nodes = (
        unwrapped_lineage["nodes"]
        if isinstance(unwrapped_lineage, dict) and "nodes" in unwrapped_lineage
        else unwrapped_lineage
    )

    assert isinstance(nodes, list)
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
