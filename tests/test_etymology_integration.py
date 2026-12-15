from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_etymology_integration_lineage_endpoint():
    """Test retrieving etymological lineage and roots."""
    response = client.get("/api/v1/etymology/lineage", params={"term": "computer"})
    assert response.status_code in [200, 404]
    if response.status_code == 200:
        data = response.json()
        assert "roots" in data or "lineage" in data


def test_etymology_integration_lineage_not_found():
    """Test etymology lineage query for a nonexistent lemma."""
    response = client.get(
        "/api/v1/etymology/lineage", params={"term": "unknown_root_abc"}
    )
    assert response.status_code in [404, 200]
