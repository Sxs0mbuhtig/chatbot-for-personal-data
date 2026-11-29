from __future__ import annotations

import os
from typing import List, Optional

from fastapi import APIRouter, Path, status
from pydantic import BaseModel, ConfigDict, Field

from app.error_envelope import (
    GuardRefusedError,
    GuardRefusedReason,
    LexiconNotFoundError,
    LookupErrorReason,
    QueryOutcome,
    QueryResponseEnvelope,
)
from services.etymology_service import (
    insert_etymological_root,
    insert_etymology_edge,
    trace_etymology_lineage,
)

router = APIRouter(prefix="/etymology", tags=["Etymology Graph"])

# Get database path from environment or default to chuon_nath_fts.db
DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")


class EtymologyNode(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    depth: int
    relation: str = Field(
        ...,
        description="Relation type: borrowing, derivation, compound_component, cognate",
    )
    root_id: Optional[int] = Field(
        None, description="ID from etymological_roots if root source"
    )
    parent_lex_id: Optional[int] = Field(
        None, description="ID from lexicon_entries if intermediate parent"
    )
    target_lex_id: Optional[int] = Field(
        None, description="ID of the target Khmer lexicon entry"
    )
    lemma_original: Optional[str] = Field(
        None, description="Original script lemma, e.g., धर्म"
    )
    transliteration: Optional[str] = Field(
        None, description="Transliteration, e.g., dharma"
    )
    language_code: Optional[str] = Field(
        None, description="Language code, e.g., sa, pi"
    )
    gloss_definition: Optional[str] = Field(None, description="Definition or gloss")


class RootCreate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    lemma_original: str = Field(..., description="Original script lemma, e.g., धर्म")
    transliteration: str = Field(..., description="Transliteration, e.g., dharma")
    language_code: str = Field(..., description="Language code, e.g., sa, pi, okhm")
    gloss_definition: Optional[str] = Field(None, description="Definition or gloss")


class EdgeCreate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    source_root_id: Optional[int] = None
    source_lexicon_id: Optional[int] = None
    target_lexicon_id: int
    relation_type: str = Field(
        ..., description="borrowing, derivation, compound_component, cognate"
    )
    morphological_note: Optional[str] = None
    confidence_score: float = Field(1.0, ge=0.0, le=1.0)


class EtymologyMutationResult(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    id: int
    message: str


class EtymologyLineageEnvelope(QueryResponseEnvelope[List[EtymologyNode]]):
    """Concrete OpenAPI 3.1 envelope binding List[EtymologyNode] as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for etymology lineage queries",
    )
    data: Optional[List[EtymologyNode]] = Field(
        default=None,
        description="Ordered etymology nodes when outcome is 'permitted'",
    )


class EtymologyMutationEnvelope(QueryResponseEnvelope[EtymologyMutationResult]):
    """Concrete OpenAPI 3.1 envelope binding EtymologyMutationResult as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for etymology root/edge mutations",
    )
    data: Optional[EtymologyMutationResult] = Field(
        default=None,
        description="Created root or edge summary when outcome is 'permitted'",
    )


@router.get(
    "/lineage/{target_id}",
    response_model=EtymologyLineageEnvelope,
    summary="Trace Etymological Lineage",
    responses={
        404: {"model": QueryResponseEnvelope, "description": "No etymology lineage found"},
        500: {"model": QueryResponseEnvelope, "description": "Etymology traversal error"},
    },
)
async def get_etymology_lineage(
    target_id: int = Path(..., description="Khmer lexicon entry ID to trace backward")
) -> EtymologyLineageEnvelope:
    """
    Traces an etymological lineage using recursive Common Table Expressions (CTEs),
    mapping a Khmer word back through its compounding and root sources (Sanskrit/Pali).
    """
    try:
        results = await trace_etymology_lineage(DB_PATH, target_id)
        if not results:
            raise LexiconNotFoundError(
                message=f"No etymology lineage found for target lexicon ID {target_id}",
                reason=LookupErrorReason.TERM_NOT_FOUND,
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"target_id": target_id},
            )
        nodes = [
            node if isinstance(node, EtymologyNode) else EtymologyNode(**node)
            for node in results
        ]
        return EtymologyLineageEnvelope(
            outcome=QueryOutcome.PERMITTED,
            reason=None,
            data=nodes,
            error=None,
        )
    except (LexiconNotFoundError, GuardRefusedError):
        raise
    except Exception as e:
        raise RuntimeError(f"Etymology traversal failed: {str(e)}") from e


@router.post(
    "/roots",
    status_code=status.HTTP_201_CREATED,
    response_model=EtymologyMutationEnvelope,
    summary="Register Etymological Root",
    responses={
        500: {"model": QueryResponseEnvelope, "description": "Root insertion failure"},
    },
)
async def create_root(root: RootCreate) -> EtymologyMutationEnvelope:
    """Register a new etymological root (Sanskrit, Pali, etc.)."""
    try:
        root_id = await insert_etymological_root(
            DB_PATH,
            root.lemma_original,
            root.transliteration,
            root.language_code,
            root.gloss_definition,
        )
        return EtymologyMutationEnvelope(
            outcome=QueryOutcome.PERMITTED,
            reason=None,
            data=EtymologyMutationResult(
                id=int(root_id),
                message="Etymological root registered successfully.",
            ),
            error=None,
        )
    except Exception as e:
        raise RuntimeError(f"Failed to insert etymological root: {str(e)}") from e


@router.post(
    "/edges",
    status_code=status.HTTP_201_CREATED,
    response_model=EtymologyMutationEnvelope,
    summary="Create Etymology Graph Edge",
    responses={
        400: {"model": QueryResponseEnvelope, "description": "Invalid edge parameters"},
        500: {"model": QueryResponseEnvelope, "description": "Edge insertion failure"},
    },
)
async def create_edge(edge: EdgeCreate) -> EtymologyMutationEnvelope:
    """Create a directed etymological relationship edge between a root/parent and a target lexicon entry."""
    try:
        edge_id = await insert_etymology_edge(
            DB_PATH,
            edge.source_root_id,
            edge.source_lexicon_id,
            edge.target_lexicon_id,
            edge.relation_type,
            edge.morphological_note,
            edge.confidence_score,
        )
        return EtymologyMutationEnvelope(
            outcome=QueryOutcome.PERMITTED,
            reason=None,
            data=EtymologyMutationResult(
                id=int(edge_id),
                message="Etymology graph edge created successfully.",
            ),
            error=None,
        )
    except ValueError as ve:
        raise GuardRefusedError(
            message=str(ve),
            reason=GuardRefusedReason.FORBIDDEN_OPERATION,
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"target_lexicon_id": edge.target_lexicon_id},
        ) from ve
    except Exception as e:
        raise RuntimeError(f"Failed to create etymology edge: {str(e)}") from e
