# app/corpus/moderator_engine.py
import logging
import os

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger("km_lexicon.moderator")


class SpellingVariant(BaseModel):
    term: str = Field(..., description="The candidate spelling variant")
    source_type: str = Field(
        ...,
        description="Origin classification: official, user_preferred, modern_media, regional_cognate",
    )
    confidence_score: float = Field(
        1.0, description="Confidence or usage frequency score between 0.0 and 1.0"
    )
    etymological_root: str | None = Field(
        None, description="Original source term (e.g., French, English, Sanskrit)"
    )


class ModerationResult(BaseModel):
    anchor_term: str
    primary_accepted: str
    variants: list[SpellingVariant] = []
    regional_equivalents: dict[str, str] = Field(default_factory=dict)
    ai_augmented_suggestion: str | None = None
    is_official: bool = True


class LinguisticModeratorEngine:
    """
    AI-augmented linguistic moderation engine for handling orthographic variance,
    loanword harmonization, and regional cognate mapping across Khmer, Thai, Lao, and Vietnamese.
    """

    def __init__(self, ollama_host: str | None = None, model_name: str = "qwen2.5"):
        self.ollama_host = ollama_host or os.getenv(
            "OLLAMA_HOST", "http://localhost:11434"
        )
        self.model_name = model_name
        self._client = httpx.AsyncClient(timeout=5.0)

        # Known authoritative overrides and localized preferences (e.g. avoiding negative prefix ambiguity)
        self.preferred_lexicon_overrides = {
            "computer": {"primary": "កុមព្យូទ័រ", "alternatives": ["កុំព្យូទ័រ", "ខុមភ្យូទ័រ"]},
            "l'ordinateur": {"primary": "ឡក៌ឌិណាទ័រ", "alternatives": ["អក៌ឌីណាទ័រ"]},
        }

    async def moderate_term(
        self, term: str, target_lang: str = "km"
    ) -> ModerationResult:
        """
        Examine an incoming term, verify against official and preferred lexicons,
        and generate AI-augmented orthographic variants and regional cognate bridges.
        """
        clean_term = term.strip().lower()

        # 1. Check local authoritative overrides / custom preferences
        if clean_term in self.preferred_lexicon_overrides:
            override = self.preferred_lexicon_overrides[clean_term]
            primary = override["primary"]
            variants = [
                SpellingVariant(
                    term=primary, source_type="user_preferred", confidence_score=1.0
                ),
                *[
                    SpellingVariant(
                        term=alt, source_type="modern_media", confidence_score=0.85
                    )
                    for alt in override["alternatives"]
                ],
            ]
            return ModerationResult(
                anchor_term=term,
                primary_accepted=primary,
                variants=variants,
                is_official=True,
            )

        # 2. Query local Ollama instance for AI-augmented phonetics and regional variants if offline match is absent
        ai_suggestion = await self._query_local_llm_moderation(term, target_lang)

        # 3. Construct default fallback variants
        default_variants = [
            SpellingVariant(term=term, source_type="official", confidence_score=0.9)
        ]
        if ai_suggestion and ai_suggestion != term:
            default_variants.append(
                SpellingVariant(
                    term=ai_suggestion,
                    source_type="modern_media",
                    confidence_score=0.75,
                    etymological_root=term,
                )
            )

        return ModerationResult(
            anchor_term=term,
            primary_accepted=term,
            variants=default_variants,
            ai_augmented_suggestion=ai_suggestion,
            is_official=False,
        )

    async def _query_local_llm_moderation(
        self, term: str, target_lang: str
    ) -> str | None:
        """Utilize self-hosted local Ollama models to generate linguistically faithful loanword variants."""
        try:
            prompt = (
                f"As a Southeast Asian computational linguist, provide the most natural modern "
                f"Khmer orthographic spelling for the loanword or term '{term}'. "
                f"Return ONLY the single best Khmer spelling string without punctuation or extra commentary."
            )
            response = await self._client.post(
                f"{self.ollama_host}/api/generate",
                json={
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,
                    "options": {"temperature": 0.1},
                },
            )
            if response.status_code == 200:
                data = response.json()
                suggestion = data.get("response", "").strip()
                if suggestion:
                    return suggestion.split()[0]  # extract first token cleanly
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
            logger.warning(f"Local Ollama moderator fallback error: {e}")
        return None
