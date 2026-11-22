import time
import logging
import sqlite3
import os
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Query, HTTPException, status
from pydantic import BaseModel, Field

from services.telemetry import telemetry_manager
from services.batch_evaluator import llm_batch_curator, KhmerLinguisticEntry
from services.expressive_engine import build_typesense_payload, expressive_engine

# Safe Typesense client import with omnichannel failover handling
try:
    from services.lexicon import ts_client, COLLECTION_NAME
except ImportError:
    try:
        import typesense
        ts_client = typesense.Client({
            "nodes": [{
                "host": os.getenv("TYPESENSE_HOST", "khmer_dict_typesense"),
                "port": os.getenv("TYPESENSE_PORT", "8108"),
                "protocol": os.getenv("TYPESENSE_PROTOCOL", "http"),
            }],
            "api_key": os.getenv("TYPESENSE_API_KEY", "xyz"),
            "connection_timeout_seconds": 2,
        })
        COLLECTION_NAME = "omnisense_lexicon"
    except Exception:
        ts_client = None
        COLLECTION_NAME = "omnisense_lexicon"

logger = logging.getLogger("km_lexicon.routers.admin")
router = APIRouter(prefix="/api/v1/admin", tags=["Admin Pipeline"])

DB_PATH = "chuon_nath_fts.db"


class CurationResponse(BaseModel):
    status: str
    min_hits: int
    auto_index: bool
    processed_count: int
    indexed_count: int
    curated_entries: List[KhmerLinguisticEntry]
    errors: List[str] = Field(default_factory=list)


@router.get("/telemetry/top", response_model=List[Dict[str, Any]])
async def get_top_unresolved_telemetry(limit: int = Query(default=50, ge=1, le=500)):
    """
    Retrieves top N unresolved search queries sorted by hit frequency from Redis/Telemetry store.
    """
    try:
        top_items = await telemetry_manager.get_top_unresolved_queries(limit=limit)
        return top_items
    except Exception as e:
        logger.error(f"Failed retrieving unresolved telemetry: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed retrieving unresolved telemetry: {str(e)}",
        )


@router.post("/curate-telemetry", response_model=CurationResponse)
async def curate_telemetry_batch(
    min_hits: int = Query(default=5, ge=1), auto_index: bool = Query(default=False)
):
    """
    Triggers LLM Batch Curator for high-frequency unresolved search queries, validates schema,
    optionally upserts documents to Typesense and SQLite, and clears processed terms from telemetry queue.
    """
    errors: List[str] = []
    indexed_count = 0

    try:
        curated_entries = await llm_batch_curator.evaluate_batch(min_hits=min_hits)
    except Exception as e:
        logger.error(f"Batch evaluation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Batch evaluation failed: {str(e)}",
        )

    processed_terms = []
    for entry in curated_entries:
        processed_terms.append(entry.norm_root)
        if auto_index:
            try:
                # 1. Upsert into Typesense collection if available
                if ts_client:
                    ts_doc = {
                        "headword": entry.input_term,
                        "norm_headword": entry.norm_root,
                        "canonical_headword": entry.canonical_headword,
                        "pos": entry.pos,
                        "register": entry.register,
                        "definition": entry.definition_km,
                        "synonyms": entry.synonyms,
                        "phonetic_variants": entry.phonetic_variants,
                        "is_official_chuon_nath": entry.is_chuon_nath_standard,
                        "source_title": "AI Automated Curation Engine",
                        "sort_index": int(time.time()),
                    }
                    payload = build_typesense_payload(ts_doc, expressive_engine)
                    ts_client.collections[COLLECTION_NAME].documents.upsert(payload)

                # 2. Persist curated entry into SQLite dictionary table with WAL config
                if os.path.exists(DB_PATH):
                    with sqlite3.connect(DB_PATH, timeout=5.0) as conn:
                        conn.execute("PRAGMA journal_mode=WAL;")
                        conn.execute("PRAGMA busy_timeout=5000;")
                        cursor = conn.cursor()
                        cursor.execute(
                            """
                            INSERT OR REPLACE INTO dictionary (headword, norm_headword, definition, pos, register)
                            VALUES (?, ?, ?, ?, ?)
                            """,
                            (
                                entry.input_term,
                                entry.norm_root,
                                entry.definition_km,
                                entry.pos if isinstance(entry.pos, str) else ", ".join(entry.pos),
                                entry.register
                            )
                        )
                        conn.commit()

                indexed_count += 1
            except Exception as e:
                err_msg = f"Failed indexing '{entry.norm_root}' into search indices: {e}"
                logger.warning(f"[Admin Curation Notice] {err_msg}")
                errors.append(err_msg)

    # Clear processed terms from Telemetry queue
    if processed_terms:
        try:
            await telemetry_manager.clear_processed_queries(processed_terms)
        except Exception as e:
            logger.warning(f"Failed clearing processed telemetry queue: {e}")

    return CurationResponse(
        status="success",
        min_hits=min_hits,
        auto_index=auto_index,
        processed_count=len(curated_entries),
        indexed_count=indexed_count,
        curated_entries=curated_entries,
        errors=errors,
    )
