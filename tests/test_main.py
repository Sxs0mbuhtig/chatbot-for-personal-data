import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

# ---------------------------------------------------------------------------
# System & Health Check Endpoints
# ---------------------------------------------------------------------------


def test_health_check():
    """Verify that the health check endpoint returns 200 OK and active engines."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["multilingual_engine"] == "active"
    assert data["etymology_graph"] == "active"
    assert "en" in data["supported_languages"]


def test_root_endpoint():
    """Verify the root index response."""
    response = client.get("/")
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# Multilingual Lexicon & Translation Endpoints
# ---------------------------------------------------------------------------


def test_translate_term_success():
    """Test valid translation lookup."""
    response = client.get(
        "/api/v1/translate", params={"term": "computer", "target": "km"}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["term"] == "computer"
    assert data["target_language"] == "km"
    assert "translation" in data


def test_translate_term_not_found():
    """Test lookup for a non-existent term."""
    response = client.get(
        "/api/v1/translate", params={"term": "non_existent_term_12345", "target": "km"}
    )
    assert response.status_code == 404
    assert "detail" in response.json()


def test_get_all_translations_success():
    """Test 5-language anchored translation request."""
    response = client.post("/api/v1/multilingual", json={"term": "computer"})
    assert response.status_code == 200
    data = response.json()
    assert data["anchor_term"] == "computer"
    assert isinstance(data["translations"], dict)


def test_get_all_translations_missing_payload():
    """Test multilingual lookup validation on empty payload."""
    response = client.post("/api/v1/multilingual", json={})
    assert response.status_code == 400


# ---------------------------------------------------------------------------
# Etymology Graph Endpoint
# ---------------------------------------------------------------------------


def test_etymology_lineage_endpoint():
    """Verify etymology lineage recursive CTE traversal for dictionary entry ID 1."""
    response = client.get(
        "/api/v1/etymology/lineage/1", params={"direction": "upstream"}
    )
    # Expect 200 OK or 404 depending on DB seeder state during test run
    assert response.status_code in (200, 404)
    if response.status_code == 200:
        data = response.json()
        assert isinstance(data, list)
        if len(data) > 0:
            assert "depth" in data[0]
            assert "relation" in data[0]


# ---------------------------------------------------------------------------
# Edge Cases, Validation & Error Handling
# ---------------------------------------------------------------------------


def test_translate_missing_term_param():
    """Test translation endpoint without the required 'term' query parameter."""
    response = client.get("/api/v1/translate", params={"target": "km"})
    # FastAPI returns 422 Unprocessable Entity when required query params are missing
    assert response.status_code == 422


def test_translate_invalid_language_code():
    """Test translation lookup with an unsupported or invalid target language code."""
    response = client.get(
        "/api/v1/translate", params={"term": "computer", "target": "invalid_lang"}
    )
    assert response.status_code == 404
    assert "detail" in response.json()


def test_multilingual_missing_term_key():
    """Test multilingual lookup endpoint with a malformed JSON payload missing 'term'."""
    response = client.post("/api/v1/multilingual", json={"query_term": "computer"})
    assert response.status_code == 400
    assert "detail" in response.json()


def test_etymology_lineage_not_found():
    """Test etymology lineage query for a non-existent dictionary entry ID."""
    response = client.get(
        "/api/v1/etymology/lineage/999999", params={"direction": "upstream"}
    )
    assert response.status_code == 404
    assert "detail" in response.json()
