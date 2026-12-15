from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SearchResultItem(BaseModel):
    model_config = ConfigDict(extra="ignore", protected_namespaces=())
    id: str
    entry_km: str
    ipa_km: str | None = None
    definition_km: str
    definitions_list: list[str] = Field(default_factory=list)
    source: str | None = "វចនានុក្រមជួន ណាត (ចេញផ្សាយគ្រឹះសករាជ ១៩៦៧)"
    pos: str | list[str] | None = "ន."
    pos_full: str | None = "នាម"


class EducationalCard(BaseModel):
    model_config = ConfigDict(extra="ignore", protected_namespaces=())
    title_km: str
    register_label_km: str
    historical_context_km: str
    is_chuon_nath_official: bool


class CompoundTermSchema(BaseModel):
    model_config = ConfigDict(extra="ignore", protected_namespaces=())
    word: str
    pos: str
    definition: str


class MilitaryContextSchema(BaseModel):
    model_config = ConfigDict(extra="ignore", protected_namespaces=())
    title: str
    explanation: str
    breakdown: list[str]
    source: str


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="ignore", protected_namespaces=())
    query: str
    grapheme_count: int
    status: str  # "exact_match", "phonetic_bridge_match", "composite_match", "loanword_match", "unmatched_queued", "success", "undefined", "error"
    is_official_chuon_nath: bool
    total: int
    resolved_variant: str | None = None
    educational_card: EducationalCard
    linguistic_analysis: dict[str, Any] = Field(default_factory=dict)
    linguistic_context: dict[str, Any] = Field(default_factory=dict)
    results: list[SearchResultItem] = Field(default_factory=list)
    compound_terms: list[CompoundTermSchema] = Field(default_factory=list)
    compound_entries: list[SearchResultItem] = Field(default_factory=list)
    categorized_compounds: dict[str, list[SearchResultItem]] = Field(
        default_factory=dict
    )
    military_reference: MilitaryContextSchema | None = None
    predictive_suggestions: list[dict[str, Any]] = Field(default_factory=list)
    composite_analysis: dict[str, Any] | None = None
