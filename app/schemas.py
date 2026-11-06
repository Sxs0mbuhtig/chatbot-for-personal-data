from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class LexiconRegister(str, Enum):
    """
    Sociolinguistic register classification tiers for Khmer and regional lexicography.
    """

    ROYAL = "royal"  # រាជសព្ទ
    MONK = "monk"  # សង្ឃសព្ទ
    FORMAL = "formal"  # ផ្លូវការ / Administrative
    COLLOQUIAL = "colloquial"  # ប្រចាំថ្ងៃ / Spoken/Everyday
    OBSOLETE = "obsolete"  # បុរាណ / Archaic/Obsolete


class LexiconEntryCreate(BaseModel):
    term: str = Field(..., description="Lexicon lemma or headword")
    definition: str = Field(..., description="Definition and linguistic metadata")
    language_code: str = Field(default="km", description="ISO 639-1 language code")
    register: Optional[LexiconRegister] = Field(
        default=None, description="Sociolinguistic register classification"
    )


class LexiconEntryUpdate(BaseModel):
    term: Optional[str] = None
    definition: Optional[str] = None
    register: Optional[LexiconRegister] = None


class LexiconEntryResponse(BaseModel):
    id: int
    term: str
    definition: str
    language_code: str
    register: Optional[LexiconRegister] = None

    class Config:
        from_attributes = True
