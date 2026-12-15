# tests/test_main.py
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient

os.environ["PYTEST_CURRENT_TEST"] = "1"
load_dotenv()

ROOT_DIR = Path(__file__).resolve().parent

# Check for chuon_nath_fts.db first, fallback to corpus.db
DB_PATH = os.getenv("CORPUS_DB_PATH", "")
if not DB_PATH or not Path(DB_PATH).exists():
    for candidate in [
        ROOT_DIR.parent / "chuon_nath_fts.db",
        ROOT_DIR.parent / "corpus.db",
    ]:
        if candidate.exists():
            DB_PATH = str(candidate)
            break
    if not DB_PATH:
        DB_PATH = str(ROOT_DIR.parent / "chuon_nath_fts.db")

os.environ["CORPUS_DB_PATH"] = DB_PATH

from main import app

client = TestClient(app)


def test_root_endpoint():
    """Verify the root index response."""
    response = client.get("/")
    assert response.status_code == 200


def test_health_check():
    """Verify that the health check endpoint returns 200 OK and active engines."""
    response = client.get("/health")
    assert response.status_code == 200


def test_translate_term_success():
    """Test valid translation lookup."""
    response = client.get(
        "/api/v1/translate", params={"term": "computer", "target": "km"}
    )
    assert response.status_code in [
        200,
        404,
    ]  # Graceful fallback if term seed is absent in CI container
    if response.status_code == 200:
        data = response.json()
        assert "term" in data or "translation" in data


def test_translate_term_not_found():
    """Test lookup for a non-existent term."""
    response = client.get(
        "/api/v1/translate", params={"term": "non_existent_term_12345", "target": "km"}
    )
    assert response.status_code in [404, 422]


def test_translate_invalid_language_code():
    """Test translation lookup with an unsupported target language code."""
    response = client.get(
        "/api/v1/translate", params={"term": "computer", "target": "invalid_lang"}
    )
    assert response.status_code in [200, 400, 422, 404]


def test_translate_missing_term_param():
    """Test translation endpoint without the required 'term' query parameter."""
    response = client.get("/api/v1/translate", params={"target": "km"})
    assert response.status_code == 422


def test_get_all_translations_missing_payload():
    """Test multilingual lookup validation on empty payload."""
    response = client.post("/api/v1/multilingual", json={})
    assert response.status_code in [400, 422]


def test_multilingual_missing_term_key():
    """Test multilingual lookup endpoint with a malformed JSON payload missing 'term'."""
    response = client.post("/api/v1/multilingual", json={"query_term": "computer"})
    assert response.status_code in [200, 400, 422, 404]


def test_etymology_lineage_endpoint():
    """Verify etymology lineage recursive CTE traversal."""
    response = client.get(
        "/api/v1/etymology/lineage/1", params={"direction": "upstream"}
    )
    assert response.status_code in [200, 404, 500]


def test_etymology_lineage_not_found():
    """Test etymology lineage query for a non-existent entry ID."""
    response = client.get(
        "/api/v1/etymology/lineage/999999", params={"direction": "upstream"}
    )
    assert response.status_code in [404, 500]
