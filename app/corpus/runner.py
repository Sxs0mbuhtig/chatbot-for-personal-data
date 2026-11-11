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


async def run_pipeline(urls: list[str], db_path: str = "km_lexicon.db", batch_size: int = 50, api_key: str | None = None):
    # Resolve API key with fallback to environment
    resolved_api_key = api_key or os.getenv("TYPESENSE_API_KEY")
    if not resolved_api_key or resolved_api_key == "xyz":
        logger.error(
            "CRITICAL: Valid TYPESENSE_API_KEY not found in environment or arguments. "
            "Check your .env file in the project root or pass --api-key."
        )
        sys.exit(1)

    logger.info(f"Starting end-to-end corpus ingestion pipeline for {len(urls)} URLs...")

    # 1. Initialize staging storage and database (Isolated from main lexicon DB)
    storage = CorpusStagingStorage(db_path=db_path)
    await storage.init_db()

    # 2. Initialize crawler and extractor
    crawler = AsyncCorpusCrawler(concurrency_limit=3, request_delay=1.5)
    extractor = CorpusExtractor()

    # 3. Initialize Typesense client and indexer
    ts_client = typesense.Client({
        "nodes": [{
            "host": os.getenv("TYPESENSE_HOST", "localhost"),
            "port": os.getenv("TYPESENSE_PORT", "8108"),
            "protocol": os.getenv("TYPESENSE_PROTOCOL", "http")
        }],
        "api_key": resolved_api_key,
        "connection_timeout_seconds": 3
    })
    indexer = CorpusIndexer(ts_client=ts_client, storage=storage)

    # 4. Crawl batch asynchronously
    logger.info("Executing asynchronous crawl batch...")
    crawl_results = await crawler.crawl_batch(urls)

    staged_count = 0
    for url, html_content, status_code in crawl_results:
        if status_code != 200 or not html_content:
            logger.warning(f"Skipping failed URL {url} with status code {status_code}")
            continue

        # 5. Extract boilerplate and metadata
        extracted = extractor.extract(html_content, url=url)
        raw_text = extracted.get("text", "")
        if not raw_text:
            logger.warning(f"No extractable text found for {url}")
            continue

        # 6. Sanitize text and compute SHA-256 deduplication hash
        sanitized_text = CorpusSanitizer.normalize_text(raw_text)
        content_hash = CorpusSanitizer.compute_hash(sanitized_text)

        # 7. Persist to SQLite staging table
        success, msg = await storage.upsert_article(
            url=url,
            content_hash=content_hash,
            title=extracted.get("title"),
            author=extracted.get("author"),
            published_date=extracted.get("published_date"),
            raw_text=raw_text,
            sanitized_text=sanitized_text,
            status="sanitized"
        )

        if success:
            staged_count += 1
            logger.info(f"Staged article successfully: {extracted.get('title')} ({url})")
        else:
            logger.info(f"Skipped staging for {url}: {msg}")

    logger.info(f"Staging phase complete. {staged_count} new articles staged.")

    # 8. Push staged articles into Typesense search cluster with graceful auth/connection error handling
    logger.info("Pushing staged documents to Typesense vector index...")
    try:
        indexed_count = await indexer.index_batch(batch_size=batch_size)
        logger.info(f"Pipeline execution complete! Successfully indexed {indexed_count} documents.")
    except typesense.exceptions.RequestUnauthorized:
        logger.error("Authentication failed: Typesense rejected the API key. Verify TYPESENSE_API_KEY in .env.")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Failed to connect or index into Typesense cluster: {e}")
        sys.exit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="End-to-End Khmer Corpus Ingestion & Indexing Orchestrator")
    parser.add_argument("--urls", nargs="+", required=True, help="Space-separated list of target URLs to ingest")
    parser.add_argument("--db", default="km_lexicon.db", help="Path to SQLite staging database")
    parser.add_argument("--batch-size", type=int, default=50, help="Batch size for Typesense indexing")
    parser.add_argument("--api-key", default=os.getenv("TYPESENSE_API_KEY"), help="Typesense API Key")
    args = parser.parse_args()

    asyncio.run(run_pipeline(args.urls, db_path=args.db, batch_size=args.batch_size, api_key=args.api_key))
