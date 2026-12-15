import asyncio
import logging
import os
from pathlib import Path

import typesense
from dotenv import load_dotenv

from app.corpus.crawler import AsyncCorpusCrawler
from app.corpus.extractor import CorpusExtractor
from app.corpus.indexer import CorpusIndexer
from app.corpus.sanitizer import CorpusSanitizer
from app.corpus.storage import CorpusStagingStorage

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

logger = logging.getLogger("km_lexicon.watcher")


class CorpusWatcherDaemon:
    """Continuous background worker managing ingestion, staging, and indexing queues."""

    def __init__(self, db_path: str = "km_lexicon.db", poll_interval: int = 60):
        self.db_path = db_path
        self.poll_interval = poll_interval
        self.storage = CorpusStagingStorage(db_path=db_path)
        self.crawler = AsyncCorpusCrawler(concurrency_limit=3, request_delay=1.5)
        self.extractor = CorpusExtractor()

        api_key = os.getenv("TYPESENSE_API_KEY")
        if not api_key or api_key == "xyz":
            raise ValueError("Invalid or missing TYPESENSE_API_KEY in environment.")

        self.ts_client = typesense.Client(
            {
                "nodes": [
                    {
                        "host": os.getenv("TYPESENSE_HOST", "localhost"),
                        "port": os.getenv("TYPESENSE_PORT", "8108"),
                        "protocol": "http",
                    }
                ],
                "api_key": api_key,
                "connection_timeout_seconds": 3,
            }
        )
        self.indexer = CorpusIndexer(ts_client=self.ts_client, storage=self.storage)

    async def init_watcher(self):
        await self.storage.init_db()
        await self.indexer.ensure_collection()
        logger.info("Corpus Watcher daemon initialized successfully.")

    async def process_queue(self, target_urls: list[str]):
        """Crawl, sanitize, stage, and index a batch of URLs."""
        crawl_results = await self.crawler.crawl_batch(target_urls)

        for url, html_content, status_code in crawl_results:
            if status_code != 200 or not html_content:
                continue

            extracted = self.extractor.extract(html_content, url=url)
            raw_text = extracted.get("text", "")
            if not raw_text:
                continue

            sanitized_text = CorpusSanitizer.normalize_text(raw_text)
            content_hash = CorpusSanitizer.compute_hash(sanitized_text)

            await self.storage.upsert_article(
                url=url,
                content_hash=content_hash,
                title=extracted.get("title"),
                author=extracted.get("author"),
                published_date=extracted.get("published_date"),
                raw_text=raw_text,
                sanitized_text=sanitized_text,
                status="sanitized",
            )

        # Push sanitized items into Typesense
        await self.indexer.index_batch(batch_size=50)

    async def run(self, initial_urls: list[str]):
        await self.init_watcher()
        while True:
            try:
                logger.info("Running scheduled corpus ingestion poll...")
                await self.process_queue(initial_urls)
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as e:
                logger.error(f"Error encountered during ingestion poll: {e}")

            logger.info(f"Sleeping for {self.poll_interval} seconds...")
            await asyncio.sleep(self.poll_interval)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    daemon = CorpusWatcherDaemon()
    # Example recurring targets or queue consumer
    urls_to_monitor = ["https://en.wikipedia.org/wiki/Khmer_language"]
    asyncio.run(daemon.run(urls_to_monitor))
