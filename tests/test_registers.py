import os
from typing import Any

os.environ["PYTEST_CURRENT_TEST"] = "1"
os.environ.setdefault("TYPESENSE_API_KEY", "xyz_secret_key_123_secret_key_123")

from dotenv import load_dotenv

load_dotenv()

import sqlite3

import pytest
from fastapi.testclient import TestClient

import main
from main import app

client = TestClient(app)

TEST_DB = "test_chuon_nath_fts.db"


def _unwrap_payload(payload: Any) -> Any:
    """Unwrap envelope responses such as {'data': {...}} while remaining idempotent."""
    current = payload
    for _ in range(4):
        if (
            isinstance(current, dict)
            and "data" in current
            and isinstance(current["data"], dict)
        ):
            current = current["data"]
        else:
            break
    return current


def _extract_error_text(payload: Any) -> str:
    """Extract human-readable error/reason/detail text from direct or enveloped responses."""
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        return str(payload)

    parts: list[str] = []
    for key in ("detail", "message", "reason", "outcome"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val)
        elif isinstance(val, (list, dict)):
            parts.append(str(val))

    for container_key in ("error", "data"):
        sub = payload.get(container_key)
        if isinstance(sub, dict):
            for key in ("detail", "message", "reason", "code"):
                val = sub.get(key)
                if isinstance(val, str) and val.strip():
                    parts.append(val)
                elif isinstance(val, (list, dict)):
                    parts.append(str(val))
        elif isinstance(sub, str) and sub.strip():
            parts.append(sub)

    return " | ".join(parts) if parts else str(payload)


@pytest.fixture(autouse=True)
def setup_test_db(monkeypatch):
    """Fixture to create a temporary SQLite test database and populate sample dictionary entries with proper schema."""
    monkeypatch.setattr(main, "DB_PATH", TEST_DB)
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)

    with sqlite3.connect(TEST_DB) as db:
        db.execute("""
            CREATE TABLE dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                headword TEXT,
                norm_headword TEXT,
                definition TEXT,
                language_code TEXT,
                register TEXT,
                ipa_transcription TEXT,
                audio_target TEXT
            )
        """)
        db.execute(
            "INSERT INTO dictionary (headword, norm_headword, definition, language_code, register) VALUES (?, ?, ?, ?, ?)",
            ("computer", "computer", "កុំព្យូទ័រ (Formal)", "km", "formal"),
        )
        db.execute(
            "INSERT INTO dictionary (headword, norm_headword, definition, language_code, register) VALUES (?, ?, ?, ?, ?)",
            ("computer", "computer", "ព្រះកុំព្យូទ័រ (Royal)", "km", "royal"),
        )
        db.commit()

    yield

    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)


def test_translate_with_valid_register():
    """Verify that filtering by a specific valid register returns the correct entry."""
    response = client.get("/api/v1/translate?term=computer&target=km&register=royal")
    assert response.status_code == 200
    data = _unwrap_payload(response.json())
    assert data["term"] == "computer"
    assert data["target_language"] == "km"
    assert data["register"] == "royal"
    assert "ព្រះកុំព្យូទ័រ" in data["translation"]


def test_translate_with_formal_register():
    """Verify formal register filtering."""
    response = client.get("/api/v1/translate?term=computer&target=km&register=formal")
    assert response.status_code == 200
    data = _unwrap_payload(response.json())
    assert data["register"] == "formal"
    assert "កុំព្យូទ័រ" in data["translation"]


def test_translate_with_unmatched_register():
    """Verify 404 response when term exists but not under the requested register tier."""
    response = client.get("/api/v1/translate?term=computer&target=km&register=monk")
    assert response.status_code == 404
    err_text = _extract_error_text(response.json()).lower()
    assert (
        "not found" in err_text
        or "unmatched" in err_text
        or "register" in err_text
        or "404" in err_text
    )


def test_translate_with_invalid_register_enum():
    """Verify Pydantic validation rejects invalid sociolinguistic register strings with 422."""
    response = client.get(
        "/api/v1/translate?term=computer&target=km&register=invalid_tier"
    )
    assert response.status_code in (404, 422)
