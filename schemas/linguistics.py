from pydantic import BaseModel, Field


class MorphologicalAnalysis(BaseModel):
    root_morpheme: str = Field(..., description="Canonical root or base form")
    infix_type: str | None = Field(
        None, description="Detected infix e.g. -n-, -m-, -b-"
    )
    subscript_sequence: list[str] = Field(
        default_factory=list, description="Detected coeng/ជើង structures"
    )
    register_shift: str | None = Field(
        None, description="A-to-O or O-to-A series modification label"
    )


class EtymologyDetail(BaseModel):
    origin_language: str = Field(
        ..., description="Pali, Sanskrit, Proto-Mon-Khmer, French, Chinese, etc."
    )
    original_script: str | None = Field(
        None, description="Original script representation (e.g., Devanagari)"
    )
    root_meaning: str | None = Field(
        None, description="Etymological meaning of the root morpheme"
    )


class PhoneticsIPA(BaseModel):
    ipa_canonical: str = Field(..., description="Canonical IPA string e.g. /lɨː/")
    register: str = Field(
        ..., description="First Register (Head-voice) or Second Register (Chest-voice)"
    )


class OrthographicAlignment(BaseModel):
    chuon_nath_standard: str = Field(
        ..., description="Canonical 1967 Chuon Nath dictionary spelling"
    )
    vannsak_reform_variant: str | None = Field(
        None, description="Keng Vannsak minimalist reform spelling variant"
    )
    modern_colloquial_phonetic: str | None = Field(
        None, description="Modern texting/informal phonetic spelling"
    )
    dispute_notes_km: str | None = Field(
        None, description="Explanation of orthographic controversy/evolution"
    )


class LinguisticAnalysis(BaseModel):
    morphology: MorphologicalAnalysis | None = None
    etymology: EtymologyDetail | None = None
    phonetics: PhoneticsIPA | None = None
    orthography: OrthographicAlignment | None = None


class UsageRegister(BaseModel):
    is_taboo_or_vulgar: bool = False
    is_anatomical: bool = False
    formal_alternative_km: str | None = (
        None  # e.g., mapping to Pali/Sanskrit formal terms
    )
    register_note_km: str | None = None  # e.g., "ពាក្យអសុរោះ ប្រប្រើប្រាស់ក្នុងភាសានិយាយ"
