import json
import logging
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Query

from khmer_normalizer import clean_khmer_text as normalize_khmer
from khmer_normalizer import sanitize_khmer_punctuation
from schemas.search import EducationalCard, SearchResponse
from services.batch_evaluator import batch_evaluator
from services.composite_etymology_engine import composite_etymology_engine
from services.expressive_engine import expressive_engine
from services.lexicon_aggregator import (
    aggregate_entry_results,
    get_lead_noun_context,
)
from services.linguistic_engine import (
    enrich_linguistic_context,
    parse_khmer_linguistics,
)
from services.pos_mapper import resolve_dependent_entry, resolve_pos_label
from services.predictive_engine import predictive_engine

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env", override=True)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("km_lexicon.routers.search")
router = APIRouter(tags=["Search Engine"])

DB_PATH = os.getenv("CORPUS_DB_PATH", "chuon_nath_fts.db")
LOG_FILE = "missing_lexicon_audit.log"
KHMER_NUMERALS = ["១", "២", "៣", "៤", "៥", "៦", "៧", "៨", "៩", "១០"]

POS_ORDER_MAP = {
    "ន.": 1,
    "កិ.": 2,
    "គុ.": 3,
    "គុ.ស.": 4,
    "កិ.គុ.": 5,
    "អ.ស.": 6,
    "និ.": 7,
}


def _init_typesense_client():
    """Initialize Typesense client safely without raising ConfigError on empty/missing keys."""
    raw_key = (os.getenv("TYPESENSE_API_KEY") or "").strip()
    if not raw_key and (os.getenv("PYTEST_CURRENT_TEST") or "pytest" in " ".join(os.sys.argv)):
        raw_key = "test-typesense-api-key"

    if not raw_key:
        return None

    host = (os.getenv("TYPESENSE_HOST") or "localhost").strip()
    protocol = (os.getenv("TYPESENSE_PROTOCOL") or "http").strip()
    port_raw = (os.getenv("TYPESENSE_PORT") or "8108").strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 8108

    try:
        import typesense

        return typesense.Client(
            {
                "nodes": [
                    {
                        "host": host,
                        "port": port,
                        "protocol": protocol,
                    }
                ],
                "api_key": raw_key,
                "connection_timeout_seconds": 2,
            }
        )
    except Exception as exc:
        logger.warning(f"Typesense client initialization skipped/failed: {exc}")
        return None


typesense_client = _init_typesense_client()
