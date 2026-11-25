from app.corpus.fsm_wired_editor_in_chief import EditorInChiefFSM
import asyncio
import argparse
import logging
import os
import sys
import typesense
from pathlib import Path
from dotenv import load_dotenv

from app.corpus.crawler import AsyncCorpusCrawler
from app.corpus.extractor import CorpusExtractor
from app.corpus.sanitizer import CorpusSanitizer
from app.corpus.storage import CorpusStagingStorage
from app.corpus.indexer import CorpusIndexer


# Correctly point 3 levels up from app/corpus/runner.py to project root (km_lexicon/)
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.runner")


#def run_pipeline(*args, **kwargs):
#    return _canon_run_pipeline(*args, **kwargs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="End-to-End Khmer Corpus Ingestion & Indexing Orchestrator")
    parser.add_argument("--urls", nargs="+", required=True, help="Space-separated list of target URLs to ingest")
    parser.add_argument("--db", default="km_lexicon.db", help="Path to SQLite staging database")
    parser.add_argument("--batch-size", type=int, default=50, help="Batch size for Typesense indexing")
    parser.add_argument("--api-key", default=os.getenv("TYPESENSE_API_KEY"), help="Typesense API Key")
    args = parser.parse_args()

    asyncio.run(EditorInChiefFSM(args.urls, db_path=args.db, batch_size=args.batch_size, api_key=args.api_key))
