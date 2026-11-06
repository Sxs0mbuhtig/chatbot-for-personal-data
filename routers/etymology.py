import os
from fastapi import APIRouter, HTTPException, Path, status
from typing import List, Optional
from pydantic import BaseModel, Field
from services.etymology_service import (
    trace_etymology_lineage,
    insert_etymological_root,
    insert_etymology_edge,
)

router = APIRouter(prefix="/etymology", tags=["Etymology Graph"])

# Get database path from environment or default to chuon_nath_fts.db
DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")


class EtymologyNode(BaseModel):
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
    lemma_original: str = Field(..., description="Original script lemma, e.g., धर्म")
    transliteration: str = Field(..., description="Transliteration, e.g., dharma")
    language_code: str = Field(..., description="Language code, e.g., sa, pi, okhm")
    gloss_definition: Optional[str] = Field(None, description="Definition or gloss")


class EdgeCreate(BaseModel):
    source_root_id: Optional[int] = None
    source_lexicon_id: Optional[int] = None
    target_lexicon_id: int
    relation_type: str = Field(
        ..., description="borrowing, derivation, compound_component, cognate"
    )
    morphological_note: Optional[str] = None
    confidence_score: float = Field(1.0, ge=0.0, le=1.0)


@router.get(
    "/lineage/{target_id}",
    response_model=List[EtymologyNode],
    summary="Trace Etymological Lineage",
)
async def get_etymology_lineage(
    target_id: int = Path(..., description="Khmer lexicon entry ID to trace backward")
):
    """
    Traces an etymological lineage using recursive Common Table Expressions (CTEs),
    mapping a Khmer word back through its compounding and root sources (Sanskrit/Pali).
    """
    try:
        results = await trace_etymology_lineage(DB_PATH, target_id)
        if not results:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No etymology lineage found for target lexicon ID {target_id}",
            )
        return results
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Etymology traversal failed: {str(e)}",
        )


@router.post(
    "/roots", status_code=status.HTTP_201_CREATED, summary="Register Etymological Root"
)
async def create_root(root: RootCreate):
    """Register a new etymological root (Sanskrit, Pali, etc.)."""
    try:
        root_id = await insert_etymological_root(
            DB_PATH,
            root.lemma_original,
            root.transliteration,
            root.language_code,
            root.gloss_definition,
        )
        return {"id": root_id, "message": "Etymological root registered successfully."}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to insert etymological root: {str(e)}",
        )


@router.post(
    "/edges", status_code=status.HTTP_201_CREATED, summary="Create Etymology Graph Edge"
)
async def create_edge(edge: EdgeCreate):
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
        return {"id": edge_id, "message": "Etymology graph edge created successfully."}
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(ve))
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create etymology edge: {str(e)}",
        )
