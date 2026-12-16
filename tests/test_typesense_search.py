from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from app.repositories.lexicon_repository import MockLexiconRepository

ROOT_DIR = Path(__file__).resolve().parent.parent

# Suppress warnings during test execution
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning)


@pytest.fixture
def mock_lexicon_repo():
    """Provides a deterministic mock repository populated with test lexicon entries."""
    return MockLexiconRepository(
        [
            {
                "id": "doc_computer_omnisense_lexicon",
                "english_anchor": "computer",
                "kh_lemma": "កុមព្យូទ័រ",
                "th_lemma": "คอมพิวเตอร์",
                "headword": "កុមព្យូទ័រ",
                "definition": "Electronic device for processing data",
                "cognate_type": "loanword",
                "search_aliases": ["computer", "ខុមភ្យូទ័រ", "កុំព្យូទ័រ", "machine"],
                "moderation_status": "user_preferred",
            }
        ]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query_term, field_name, expected_value, expected_cognate_type",
    [
        ("computer", "th_lemma", "คอมพิวเตอร์", "loanword"),
        ("computer", "kh_lemma", "កុមព្យូទ័រ", "loanword"),
    ],
)
async def test_multilingual_regional_cognate_lookup(
    mock_lexicon_repo, query_term, field_name, expected_value, expected_cognate_type
):
    """Verify multi-language regional cognates across Khmer, Thai, and English anchors using mock repository boundary."""
    results = await mock_lexicon_repo.search_entries(
        query=query_term,
        search_fields=["english_anchor", "kh_lemma", "th_lemma", "search_aliases"],
    )
    assert len(results) > 0, f"No results found for query term: {query_term}"

    doc = results[0]
    assert doc["english_anchor"] == query_term
    assert doc[field_name] == expected_value
    assert doc["cognate_type"] == expected_cognate_type


@pytest.mark.asyncio
async def test_search_chuon_nath_dictionary_entries(mock_lexicon_repo):
    """Verify searching dictionary entries using custom user spelling preference."""
    query_term = "កុមព្យូទ័រ"
    results = await mock_lexicon_repo.search_entries(
        query=query_term, search_fields=["headword", "search_aliases"]
    )

    assert len(results) > 0, (
        "No dictionary entries found matching custom Khmer lemma query."
    )
    doc = results[0]
    assert "headword" in doc
    assert "definition" in doc
    assert doc["headword"] == query_term


@pytest.mark.asyncio
async def test_search_regional_cognates(mock_lexicon_repo):
    """Verify searching regional cognate records using mock repository boundary."""
    results = await mock_lexicon_repo.search_entries(
        query="computer",
        search_fields=["english_anchor", "kh_lemma", "th_lemma", "search_aliases"],
    )

    assert len(results) > 0, "No regional cognate records found for anchor: computer"
    cognate_hit = results[0]
    assert cognate_hit["english_anchor"] == "computer"
    assert cognate_hit["th_lemma"] == "คอมพิวเตอร์"
    assert cognate_hit["kh_lemma"] == "កុមព្យូទ័រ"
    assert cognate_hit["cognate_type"] == "loanword"


@pytest.mark.asyncio
async def test_ai_augmented_search_aliases_and_moderation(mock_lexicon_repo):
    """Verify that querying via alternative spelling aliases and AI moderator metadata returns correct records."""
    results = await mock_lexicon_repo.search_entries(
        query="ខុមភ្យូទ័រ", search_fields=["search_aliases", "kh_lemma", "headword"]
    )

    assert len(results) > 0, (
        "Failed to retrieve document via AI moderator search_aliases variant."
    )
    doc = results[0]

    assert doc["kh_lemma"] == "កុមព្យូទ័រ"
    assert "search_aliases" in doc
    assert "ខុមភ្យូទ័រ" in doc["search_aliases"]

    if "moderation_status" in doc:
        assert doc["moderation_status"] in [
            "official",
            "user_preferred",
            "modern_media",
            "regional_cognate",
        ]
