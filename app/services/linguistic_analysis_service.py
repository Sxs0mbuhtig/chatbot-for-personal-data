# app/services/linguistic_analysis_service.py
from pydantic import BaseModel, Field


class LinguisticVariant(BaseModel):
    term: str = Field(..., description="The candidate orthographic form")
    source_type: str = Field(
        ..., description="Classification: official, user_preferred, modern_media"
    )
    confidence: float = Field(1.0, description="Confidence score between 0.0 and 1.0")


class LinguisticAnalysisResult(BaseModel):
    anchor_term: str
    primary_form: str
    variants: list[LinguisticVariant] = []
    notes: str | None = None


class LinguisticAnalysisService:
    """
    Pure computational linguistics service for Khmer and regional cognate harmonization,
    completely decoupled from external search infrastructure and network clients.
    """

    def __init__(self):
        # Authoritative localized rules and preference overrides
        self.lexicon_preferences = {
            "computer": {
                "primary": "កុមព្យូទ័រ",
                "alternatives": ["កុំព្យូទ័រ", "ខុមភ្យូទ័រ"],
                "rationale": "Avoids negative prefix ambiguity associated with កុំ-",
            }
        }

    def analyze_term(
        self, term: str, target_lang: str = "km"
    ) -> LinguisticAnalysisResult:
        """
        Analyze an incoming anchor term and generate orthographic variants
        using internal linguistic rules and local heuristics.
        """
        clean_term = term.strip().lower()

        if clean_term in self.lexicon_preferences:
            pref = self.lexicon_preferences[clean_term]
            primary = pref["primary"]
            variants = [
                LinguisticVariant(
                    term=primary, source_type="user_preferred", confidence=1.0
                ),
                *[
                    LinguisticVariant(
                        term=alt, source_type="modern_media", confidence=0.85
                    )
                    for alt in pref["alternatives"]
                ],
            ]
            return LinguisticAnalysisResult(
                anchor_term=term,
                primary_form=primary,
                variants=variants,
                notes=pref["rationale"],
            )

        # Default fallback for unmapped terms
        return LinguisticAnalysisResult(
            anchor_term=term,
            primary_form=term,
            variants=[
                LinguisticVariant(term=term, source_type="official", confidence=0.9)
            ],
        )
