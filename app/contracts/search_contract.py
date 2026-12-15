# app/contracts/search_contract.py
from typing import Any

from pydantic import BaseModel


class LexiconSearchContract(BaseModel):
    id: str
    english_anchor: str
    kh_lemma: str
    th_lemma: str
    headword: str
    definition: str
    cognate_type: str
    search_aliases: list[str]
    moderation_status: str


def validate_search_response_contract(response_hits: list[dict[str, Any]]) -> bool:
    """Validates that search response payloads conform strictly to the lexicon index contract."""
    for hit in response_hits:
        # Validate through Pydantic model contract
        LexiconSearchContract(**hit)
    return True
