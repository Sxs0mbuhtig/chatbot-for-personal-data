import warnings
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field

from typing import Optional
from pydantic import BaseModel, ConfigDict

# Suppress Pydantic V2 field shadowing warnings for API contract fields like 'register'
warnings.filterwarnings("ignore", category=UserWarning, message=".*shadows an attribute in parent.*")

class LexiconRegister(str, Enum):
    """
    Sociolinguistic register classification tiers for Khmer and regional lexicography.
    """

    ROYAL = "royal"  # រាជសព្ទ
    MONK = "monk"  # សង្ឃសព្ទ
    FORMAL = "formal"  # ផ្លូវការ / Administrative
    COLLOQUIAL = "colloquial"  # ប្រចាំថ្ងៃ / Spoken/Everyday
    OBSOLETE = "obsolete"  # បុរាណ / Archaic/Obsolete

class TranslationResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        protected_namespaces=()
    )

    term: Optional[str] = None
    definition: Optional[str] = None
    register: Optional[str] = None
    ipa_transcription: Optional[str] = None
    audio_target: Optional[str] = None
    target_language: Optional[str] = "km"
    translation: Optional[str] = None


class LexiconEntryCreate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    headword: str
    norm_headword: Optional[str] = None
    pos: Optional[str] = None
    definition: str
    register: Optional[str] = None
    ipa_transcription: Optional[str] = None
    audio_target: Optional[str] = None


class LexiconEntryUpdate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    definition: Optional[str] = None
    register: Optional[str] = None
    ipa_transcription: Optional[str] = None
    audio_target: Optional[str] = None


class LexiconEntryResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        protected_namespaces=()
    )

    id: int
    headword: str
    norm_headword: Optional[str] = None
    pos: Optional[str] = None
    definition: str
    register: Optional[str] = None
    ipa_transcription: Optional[str] = None
    audio_target: Optional[str] = None
