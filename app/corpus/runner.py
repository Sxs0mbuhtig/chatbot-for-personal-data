import asyncio
import argparse
import logging
import os
import typesense
from app.corpus.crawler import AsyncCorpusCrawler
from app.corpus.extractor import CorpusExtractor
from app.corpus.sanitizer import CorpusSanitizer
from app.corpus.storage import CorpusStagingStorage
from app.corpus.indexer import CorpusIndexer
import warnings
from pathlib import Path
from dotenv import load_dotenv

# Correctly point 3 levels up from app/corpus/runner.py to project root (km_lexicon/)
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.runner")


async def run_pipeline(urls: list[str], db_path: str = "km_lexicon.db", batch_size: int = 50, api_key: str = "xyz"):
    logger.info(f"Starting end-to-end corpus ingestion pipeline for {len(urls)} URLs...")

    # 1. Initialize storage and database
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
        "api_key": api_key,
        "connection_timeout_seconds": 2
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

    # 8. Push staged articles into Typesense search cluster
    logger.info("Pushing staged documents to Typesense vector index...")
    indexed_count = await indexer.index_batch(batch_size=batch_size)
    logger.info(f"Pipeline execution complete! Successfully indexed {indexed_count} documents.")

async def ensure_collection(self):
        """Ensure the Typesense collection for corpus documents exists with proper schema."""
        schema = {
            "name": CORPUS_COLLECTION_NAME,
            "fields": [
                {"name": "id", "type": "string"},
                {"name": "url", "type": "string"},
                {"name": "title", "type": "string", "optional": True},
                {"name": "author", "type": "string", "optional": True},
                {"name": "published_date", "type": "string", "optional": True, "facet": True},
                {"name": "content", "type": "string"},
                {"name": "content_hash", "type": "string", "facet": True},
            ],
        }
        try:
            self.ts_client.collections[CORPUS_COLLECTION_NAME].retrieve()
            logger.info(f"Typesense collection '{CORPUS_COLLECTION_NAME}' already exists.")
        except Exception:
            logger.info(f"Creating Typesense collection '{CORPUS_COLLECTION_NAME}'...")
            self.ts_client.collections.create(schema)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="End-to-End Khmer Corpus Ingestion & Indexing Orchestrator")
    parser.add_argument("--urls", nargs="+", required=True, help="Space-separated list of target URLs to ingest")
    parser.add_argument("--db", default="km_lexicon.db", help="Path to SQLite staging database")
    parser.add_argument("--batch-size", type=int, default=50, help="Batch size for Typesense indexing")
    parser.add_argument("--api-key", default=os.getenv("TYPESENSE_API_KEY", "xyz"), help="Typesense API Key")
    args = parser.parse_args()

    asyncio.run(run_pipeline(args.urls, db_path=args.db, batch_size=args.batch_size, api_key=args.api_key))
