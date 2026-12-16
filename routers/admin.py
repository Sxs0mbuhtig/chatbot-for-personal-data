from __future__ import annotations

import logging
import os
import sqlite3
import time
from typing import Any

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field

from app.error_envelope import (
    GuardRefusedError,
    GuardRefusedReason,
    QueryOutcome,
    QueryResponseEnvelope,
)
from services.batch_evaluator import KhmerLinguisticEntry, llm_batch_curator
from services.expressive_engine import build_typesense_payload, expressive_engine
from services.telemetry import telemetry_manager

# Safe Typesense client import with omnichannel failover handling
try:
    from services.lexicon import COLLECTION_NAME, ts_client
except ImportError:
    try:
        import typesense

        ts_client = typesense.Client(
            {
                "nodes": [
                    {
                        "host": os.getenv("TYPESENSE_HOST", "khmer_dict_typesense"),
                        "port": os.getenv("TYPESENSE_PORT", "8108"),
                        "protocol": os.getenv("TYPESENSE_PROTOCOL", "http"),
                    }
                ],
                "api_key": os.getenv(
                    "TYPESENSE_API_KEY", os.getenv("TYPESENSE_API_KEY", "")
                ),
                "connection_timeout_seconds": 2,
            }
        )
        COLLECTION_NAME = "omnisense_lexicon"
    except (OSError, RuntimeError, ValueError, TypeError):
        ts_client = None
        COLLECTION_NAME = "omnisense_lexicon"

logger = logging.getLogger("km_lexicon.routers.admin")
router = APIRouter(prefix="/api/v1/admin", tags=["Admin Pipeline"])

DB_PATH = os.getenv("CORPUS_DB_PATH") or os.getenv("DB_PATH") or "chuon_nath_fts.db"


class CurationResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    status: str
    min_hits: int
    auto_index: bool
    processed_count: int
    indexed_count: int
    curated_entries: list[KhmerLinguisticEntry]
    errors: list[str] = Field(default_factory=list)


class TelemetryTopEnvelope(QueryResponseEnvelope[list[dict[str, Any]]]):
    """Concrete OpenAPI 3.1 envelope binding unresolved telemetry items as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for admin telemetry lookup",
    )
    data: list[dict[str, Any]] | None = Field(
        default=None,
        description="Top unresolved telemetry queries when outcome is 'permitted'",
    )


class CurationEnvelope(QueryResponseEnvelope[CurationResponse]):
    """Concrete OpenAPI 3.1 envelope binding CurationResponse as `data`."""

    outcome: QueryOutcome = Field(
        default=QueryOutcome.PERMITTED,
        description="Deterministic outcome for batch curation runs",
    )
    data: CurationResponse | None = Field(
        default=None,
        description="Curation batch execution summary when outcome is 'permitted'",
    )


@router.get(
    "/telemetry/top",
    response_model=TelemetryTopEnvelope,
    responses={
        403: {"model": QueryResponseEnvelope, "description": "Admin operation refused"},
        500: {
            "model": QueryResponseEnvelope,
            "description": "Telemetry retrieval failure",
        },
    },
)
async def get_top_unresolved_telemetry(
    limit: int = Query(default=50, ge=1, le=500),
) -> TelemetryTopEnvelope:
    """
    Retrieves top N unresolved search queries sorted by hit frequency from Redis/Telemetry store.
    """
    try:
        top_items = await telemetry_manager.get_top_unresolved_queries(limit=limit)
        items_list = list(top_items) if top_items is not None else []
        return TelemetryTopEnvelope(
            outcome=QueryOutcome.PERMITTED,
            reason=None,
            data=items_list,
            error=None,
        )
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
        logger.error(f"Failed retrieving unresolved telemetry: {e}")
        raise RuntimeError(f"Failed retrieving unresolved telemetry: {e!s}") from e


@router.post(
    "/curate-telemetry",
    response_model=CurationEnvelope,
    responses={
        403: {"model": QueryResponseEnvelope, "description": "Admin curation refused"},
        500: {"model": QueryResponseEnvelope, "description": "Batch curation failure"},
    },
)
async def curate_telemetry_batch(
    min_hits: int = Query(default=5, ge=1),
    auto_index: bool = Query(default=False),
) -> CurationEnvelope:
    """
    Triggers LLM Batch Curator for high-frequency unresolved search queries, validates schema,
    optionally upserts documents to Typesense and SQLite, and clears processed terms from telemetry queue.
    """
    errors: list[str] = []
    indexed_count = 0

    try:
        curated_entries = await llm_batch_curator.evaluate_batch(min_hits=min_hits)
    except PermissionError as pe:
        raise GuardRefusedError(
            message=str(pe) or "Batch curation refused by policy",
            reason=GuardRefusedReason.FORBIDDEN_OPERATION,
            status_code=status.HTTP_403_FORBIDDEN,
        ) from pe
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
        logger.error(f"Batch evaluation failed: {e}")
        raise RuntimeError(f"Batch evaluation failed: {e!s}") from e

    processed_terms: list[str] = []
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
                                entry.pos
                                if isinstance(entry.pos, str)
                                else ", ".join(entry.pos),
                                entry.register,
                            ),
                        )
                        conn.commit()

                indexed_count += 1
            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
                err_msg = (
                    f"Failed indexing '{entry.norm_root}' into search indices: {e}"
                )
                logger.warning(f"[Admin Curation Notice] {err_msg}")
                errors.append(err_msg)

    # Clear processed terms from Telemetry queue
    if processed_terms:
        try:
            await telemetry_manager.clear_processed_queries(processed_terms)
        except (OSError, RuntimeError, ValueError, TypeError) as e:
            logger.warning(f"Failed clearing processed telemetry queue: {e}")

    curation_payload = CurationResponse(
        status="success",
        min_hits=min_hits,
        auto_index=auto_index,
        processed_count=len(curated_entries),
        indexed_count=indexed_count,
        curated_entries=curated_entries,
        errors=errors,
    )
    return CurationEnvelope(
        outcome=QueryOutcome.PERMITTED,
        reason=None,
        data=curation_payload,
        error=None,
    )
