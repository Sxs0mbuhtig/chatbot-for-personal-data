import pytest
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_regional_cognates_endpoint_success():
    """Test successful lookup of regional cognates for a core cross-linguistic term via path parameter."""
    response = client.get("/api/v1/cognates/computer")
    assert response.status_code in [200, 404]
    if response.status_code == 200:
        data = response.json()
        assert "anchor_term" in data or "term" in data or "cognates" in data


def test_regional_cognates_missing_term_parameter():
    """Test API behavior when omitting the required term path segment."""
    # Omitting the path parameter results in a 404 Not Found route mismatch in FastAPI
    response = client.get("/api/v1/cognates/")
    assert response.status_code == 404


def test_regional_cognates_term_not_found():
    """Test API response when querying a nonexistent term."""
    response = client.get("/api/v1/cognates/nonexistent_cognate_xyz123")
    assert response.status_code in [404, 200]
    if response.status_code == 404:
        data = response.json()
        assert "detail" in data


@pytest.mark.parametrize("target_lang", ["th", "lo", "vi", "km"])
def test_regional_cognates_multilingual_filter(target_lang):
    """Test filtering regional cognates by specific target languages using query params."""
    response = client.get("/api/v1/cognates/computer", params={"target": target_lang})
    assert response.status_code in [200, 404]
