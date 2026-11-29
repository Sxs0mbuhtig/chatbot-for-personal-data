from __future__ import annotations

import warnings
from enum import Enum
from typing import Generic, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field

# Suppress Pydantic V2 field shadowing warnings for API contract fields like 'register'
warnings.filterwarnings("ignore", category=UserWarning, message=".*shadows an attribute in parent.*")

T = TypeVar("T")


class LexiconRegister(str, Enum):
    """
    Sociolinguistic register classification tiers for Khmer and regional lexicography.
    """

    ROYAL = "royal"  # រាជសព្ទ
    MONK = "monk"  # សង្ឃសព្ទ
    FORMAL = "formal"  # ផ្លូវការ / Administrative
    COLLOQUIAL = "colloquial"  # ប្រចាំថ្ងៃ / Spoken/Everyday
    OBSOLETE = "obsolete"  # បុរាណ / Archaic/Obsolete


class QueryOutcome(str, Enum):
    """Deterministic outcome states across public endpoints."""

    PERMITTED = "permitted"
    GUARD_REFUSED = "guard-refused"
    RATE_LIMITED = "rate-limited"
    NOT_FOUND = "not-found"
    VALIDATION_ERROR = "validation-error"
    INTERNAL_ERROR = "internal-error"


class GuardRefusedReason(str, Enum):
    """Reason codes when a request is refused by policy or register guards."""

    DISALLOWED_REGISTER = "disallowed_register"
    POLICY_BLOCKED = "policy_blocked"
    FORBIDDEN_OPERATION = "forbidden_operation"


class RateLimitedReason(str, Enum):
    """Reason codes when a request is throttled or queue-limited."""

    RATE_LIMIT_EXCEEDED = "rate_limit_exceeded"
    QUEUE_SATURATED = "queue_saturated"


class LookupErrorReason(str, Enum):
    """Reason codes for lookup misses, validation issues, and unexpected faults."""

    TERM_NOT_FOUND = "term_not_found"
    REGISTER_NOT_FOUND = "register_not_found"
    BLANK_INPUT = "blank_input"
    SCHEMA_VALIDATION_FAILED = "schema_validation_failed"
    UNEXPECTED_ERROR = "unexpected_error"


class ErrorPayload(BaseModel):
    """Structured error block included in non-permitted envelopes."""

    model_config = ConfigDict(protected_namespaces=())

    code: str = Field(..., description="Deterministic reason code")
    message: str = Field(..., description="Human-readable error summary")
    detail: Optional[object] = Field(default=None, description="Optional structured context")


class QueryResponseEnvelope(BaseModel, Generic[T]):
    """Generic response/error envelope for public endpoints."""

    model_config = ConfigDict(protected_namespaces=())

    outcome: QueryOutcome = Field(..., description="Deterministic request outcome")
    reason: Optional[str] = Field(
        default=None,
        description="Reason code when outcome is non-permitted or diagnostic",
    )
    data: Optional[T] = Field(
        default=None,
        description="Payload when outcome is permitted",
    )
    error: Optional[ErrorPayload] = Field(
        default=None,
        description="Structured error payload when outcome is non-permitted",
    )


class TranslationResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        protected_namespaces=()
    )

    term: Optional[str] = None
    definition: Optional[str] = None
    register: Optional[LexiconRegister | str] = None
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
    register: Optional[LexiconRegister | str] = None
    ipa_transcription: Optional[str] = None
    audio_target: Optional[str] = None


class LexiconEntryUpdate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    definition: Optional[str] = None
    register: Optional[LexiconRegister | str] = None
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
    register: Optional[LexiconRegister | str] = None
    ipa_transcription: Optional[str] = None
    audio_target: Optional[str] = None


class TranslationEnvelope(QueryResponseEnvelope[TranslationResponse]):
    """Concrete envelope schema binding TranslationResponse for OpenAPI 3.1."""


class LexiconEntryEnvelope(QueryResponseEnvelope[LexiconEntryResponse]):
    """Concrete envelope schema binding LexiconEntryResponse for OpenAPI 3.1."""
