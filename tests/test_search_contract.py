# tests/test_search_contract.py
from app.contracts.search_contract import validate_search_response_contract


def test_lexicon_search_contract_compliance():
    """Verify that mock or repository search outputs adhere to the rigid index contract."""
    mock_payload = [
        {
            "id": "doc_contract_01",
            "english_anchor": "computer",
            "kh_lemma": "កុមព្យូទ័រ",
            "th_lemma": "คอมพิวเตอร์",
            "headword": "កុមព្យូទ័រ",
            "definition": "Electronic device for processing data",
            "cognate_type": "loanword",
            "search_aliases": ["computer", "ខុមភ្យូទ័រ"],
            "moderation_status": "user_preferred",
        }
    ]

    assert validate_search_response_contract(mock_payload) is True
