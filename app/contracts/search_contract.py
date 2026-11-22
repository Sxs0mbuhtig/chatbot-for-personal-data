# app/contracts/search_contract.py
from typing import Dict, Any, List
from pydantic import BaseModel, Field

class LexiconSearchContract(BaseModel):
    id: str
    english_anchor: str
    kh_lemma: str
    th_lemma: str
    headword: str
    definition: str
    cognate_type: str
    search_aliases: List[str]
    moderation_status: str

def validate_search_response_contract(response_hits: List[Dict[str, Any]]) -> bool:
    """Validates that search response payloads conform strictly to the lexicon index contract."""
    for hit in response_hits:
        # Validate through Pydantic model contract
        LexiconSearchContract(**hit)
    return True
