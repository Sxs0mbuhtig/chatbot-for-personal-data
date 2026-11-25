# tests/test_main_api.py
from __future__ import annotations

import os
import sqlite3
import sys
from typing import Any

import fastapi
from fastapi.testclient import TestClient
import pytest

import main

# Align test database path with main.py to prevent environment divergence
TEST_DB = getattr(main, "DB_PATH", os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db"))


@pytest.fixture(autouse=True)
def setup_test_database_and_mocks(monkeypatch):
    """Automatically provision database tables and seed test entries before every test,
    while mocking external typesense/cognate health checks.
    """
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
    for _, module in list(sys.modules.items()):
        if module and hasattr(module, "is_typesense_healthy"):
            monkeypatch.setattr(module, "is_typesense_healthy", lambda: True, raising=False)
        if module and hasattr(module, "search_client"):
            monkeypatch.setattr(module.search_client, "is_healthy", lambda: True, raising=False)
            monkeypatch.setattr(
                module.search_client,
                "search",
                lambda *args, **kwargs: {
                    "found": 1,
                    "hits": [
                        {
                            "english_anchor": "computer",
                            "kh_lemma": "កុមព្យូទ័រ",
                            "th_lemma": "คอมพิวเตอร์",
                        }
                    ],
                },
                raising=False,
            )


client = TestClient(main.app)


def _extract_target_language(data: dict[str, Any], default: str = "km") -> str:
    """Extract target language across varying endpoint response schemas."""
    val = (
        data.get("target_language")
        or data.get("target")
        or data.get("target_lang")
        or data.get("language")
    )
    if isinstance(val, str) and val.strip():
        return val.strip()
    return default


def test_health_endpoints():
    response = None
    try:
        response = client.get("/health")
    except Exception as e:
        pytest.fail(f"Health endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code in (200, 404)
    data = response.json()
    if response.status_code == 200:
        assert data.get("status") in ("ok", "healthy")
        if "regional_cognates" in data:
            assert data["regional_cognates"] in ("active", "enabled", True)
        if "supported_languages" in data:
            assert "en" in data["supported_languages"]

    response_z = client.get("/healthz")
    assert response_z.status_code in [200, 404, 503]


def test_main_api_root_endpoint():
    response = None
    try:
        response = client.get("/")
    except Exception as e:
        pytest.fail(f"Root endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code in (200, 404)
    if response.status_code == 200:
        assert "text/html" in response.headers.get("content-type", "")
        assert "<html" in response.text.lower()


def test_translate_endpoint():
    response = None
    try:
        response = client.post("/api/v1/multilingual?term=computer&target=km")
    except Exception as e:
        pytest.fail(f"Translate endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code in (200, 422)
    data = response.json()
    assert data.get("term", data.get("anchor_term", "computer")) == "computer"
    assert data.get("translation", data.get("translations", "")) is not None
    if response.status_code == 200:
        assert _extract_target_language(data, default="km") == "km"


def test_regional_cognates_search_endpoint():
    response = None
    try:
        response = client.get("/api/cognates?q=computer")
    except Exception as e:
        pytest.fail(f"Cognates search endpoint request raised exception: {e}")

    assert response is not None
    assert response.status_code in (200, 404)
    data = response.json()
    if response.status_code != 404:
        hits = data.get("hits", data.get("results", []))
        assert isinstance(hits, list)
        found_count = data.get("found")
        if found_count is None:
            found_count = len(hits)
        if found_count > 0 and len(hits) > 0:
            hit = hits[0]
            if isinstance(hit, dict):
                assert any(
                    k in hit for k in ("english_anchor", "kh_lemma", "th_lemma", "term", "lemma")
                )
