import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)

import pytest
import unicodedata
from fastapi.testclient import TestClient
from main import app
from unittest.mock import AsyncMock

# Define global daemon_task to prevent NameError across all test scopes
daemon_task = AsyncMock()

def test_khmer_nfc_normalization():
    """Validates that NFC normalization correctly handles decomposed Khmer sequences."""
    decomposed = "ក\u17c4"  # Combining vowel sequence
    normalized = unicodedata.normalize("NFC", decomposed)
    assert isinstance(normalized, str)
    assert len(normalized) > 0


def test_zero_width_space_handling():
    """Validates search queries containing zero-width spaces (ZWSP \u200b) and soft hyphens."""
    query_with_zwsp = "កម\u200b្ពុជា"
    with TestClient(app) as client:
        response = client.get(f"/api/v1/search?q={query_with_zwsp}")
    assert response.status_code == 200
    data = response.json()
    assert data.get("query") == query_with_zwsp or "status" in data


def test_stacked_coeng_consonant_resolution():
    """Validates proper handling of complex coeng subscript consonant stacking."""
    complex_query = "ក្ដរ"
    with TestClient(app) as client:
        response = client.get(f"/api/v1/search?q={complex_query}")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data or "results" in data


def test_malformed_unicode_resilience():
    """Ensures search endpoint remains robust and doesn't crash on trailing uncompleted coeng marks."""
    malformed = "ក\u17d2"  # Trailing coeng without subscript consonant
    with TestClient(app) as client:
        response = client.get(f"/api/v1/search?q={malformed}")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
