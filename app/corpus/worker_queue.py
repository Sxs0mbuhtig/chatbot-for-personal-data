import asyncio
import logging
import os
import random
import sys
from pathlib import Path

import aiosqlite
import typesense
from dotenv import load_dotenv

from app.corpus.crawler import AsyncCorpusCrawler
from app.corpus.db_config import get_configured_aiosqlite_connection
from app.corpus.extractor import CorpusExtractor
from app.corpus.indexer import CorpusIndexer
from app.corpus.sanitizer import CorpusSanitizer
from app.corpus.storage import CorpusStagingStorage

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("km_lexicon.worker")


class LedgerCorpusWorker:
    async def process_payload(self, payload):
        return {"status": "error", "payload": payload}

    async def initialize(self):
        self._initialized = True

    """Asynchronous worker queue with exponential backoff, jitter, dead-letter queue (DLQ),
    and optimized WAL-mode database connections.
    """

    def __init__(
        self,
        db_path: str = "km_lexicon.db",
        concurrency: int = 3,
        max_retries: int = 3,
        base_backoff_sec: float = 2.0,
        max_backoff_sec: float = 60.0,
    ):
        self.db_path = db_path
        self.concurrency = concurrency
        self.max_retries = max_retries
        self.base_backoff_sec = base_backoff_sec
        self.max_backoff_sec = max_backoff_sec

        self.storage = CorpusStagingStorage(db_path=db_path)
        self.crawler = AsyncCorpusCrawler(
            concurrency_limit=concurrency, request_delay=1.5
        )
        self.extractor = CorpusExtractor()

        api_key = os.getenv("TYPESENSE_API_KEY")
        if not api_key or api_key == "xyz":
            logger.error("Critical: Valid TYPESENSE_API_KEY required in environment.")
            sys.exit(1)

        ts_client = typesense.Client(
            {
                "nodes": [
                    {
                        "host": os.getenv("TYPESENSE_HOST", "localhost"),
                        "port": os.getenv("TYPESENSE_PORT", "8108"),
                        "protocol": os.getenv("TYPESENSE_PROTOCOL", "http"),
                    }
                ],
                "api_key": api_key,
                "connection_timeout_seconds": 3,
            }
        )
        self.indexer = CorpusIndexer(ts_client=ts_client, storage=self.storage)
        self.queue: asyncio.Queue[dict] = asyncio.Queue()
        self._shutdown_event = asyncio.Event()

    async def init_schema_extensions(self):
        """Ensure staging database includes retry tracking columns and dead-letter states with WAL mode."""
        async with get_configured_aiosqlite_connection(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS articles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    content_hash TEXT UNIQUE NOT NULL,
                    title TEXT,
                    author TEXT,
                    published_date TEXT,
                    raw_text TEXT,
                    sanitized_text TEXT,
                    status TEXT DEFAULT 'pending',
                    retry_count INTEGER DEFAULT 0,
                    last_error TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.commit()

    async def enqueue_urls(self, urls: list[str]):
        """Stage new URLs into the queue in a single batched transaction using WAL mode."""
        async with get_configured_aiosqlite_connection(self.db_path) as db:
            params = [(url, f"pending_hash_{url}") for url in urls]
            await db.executemany(
                "INSERT OR IGNORE INTO articles (url, content_hash, status) VALUES (?, ?, 'pending')",
                params,
            )
            await db.commit()

        # Load pending items into asyncio memory queue efficiently
        async with get_configured_aiosqlite_connection(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT id, url, retry_count FROM articles WHERE status = 'pending'"
            ) as cursor:
                async for row in cursor:
                    await self.queue.put(dict(row))

    async def worker_loop(self, worker_id: int):
        """Consumer worker loop processing items with backoff and DLQ routing."""
        while not self._shutdown_event.is_set():
            try:
                task = await asyncio.wait_for(self.queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue

            task_id = task["id"]
            url = task["url"]
            retry_count = task["retry_count"]

            logger.info(
                f"[Worker-{worker_id}] Processing task ID {task_id}: {url} (Attempt {retry_count + 1})"
            )

            try:
                # 1. Crawl & Extract
                crawl_results = await self.crawler.crawl_batch([url])
                _, html_content, status_code = crawl_results[0]

                if status_code != 200 or not html_content:
                    raise ValueError(f"HTTP status {status_code} received.")

                extracted = self.extractor.extract(html_content, url=url)
                raw_text = extracted.get("text", "")
                if not raw_text:
                    raise ValueError("No extractable text found in document.")

                # 2. Sanitize & Hash
                sanitized_text = CorpusSanitizer.normalize_text(raw_text)
                content_hash = CorpusSanitizer.compute_hash(sanitized_text)

                # 3. Update Staging Storage
                success, msg = await self.storage.upsert_article(
                    url=url,
                    content_hash=content_hash,
                    title=extracted.get("title"),
                    author=extracted.get("author"),
                    published_date=extracted.get("published_date"),
                    raw_text=raw_text,
                    sanitized_text=sanitized_text,
                    status="sanitized",
                )

                if not success:
                    logger.warning(
                        f"[Worker-{worker_id}] Staging skipped for {url}: {msg}"
                    )

                # 4. Push to Typesense Indexer
                await self.indexer.index_batch(batch_size=1)

                # Mark completed using configured connection
                async with get_configured_aiosqlite_connection(self.db_path) as db:
                    await db.execute(
                        "UPDATE articles SET status = 'indexed', last_error = NULL WHERE id = ?",
                        (task_id,),
                    )
                    await db.commit()

                logger.info(
                    f"[Worker-{worker_id}] Successfully processed and indexed task ID {task_id}"
                )

            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as e:
                error_msg = str(e)
                logger.error(
                    f"[Worker-{worker_id}] Task ID {task_id} failed: {error_msg}"
                )

                new_retry_count = retry_count + 1
                async with get_configured_aiosqlite_connection(self.db_path) as db:
                    if new_retry_count >= self.max_retries:
                        logger.error(
                            f"[Worker-{worker_id}] Task ID {task_id} reached max retries ({self.max_retries}). Moving to Dead-Letter state."
                        )
                        await db.execute(
                            "UPDATE articles SET status = 'dead_letter', retry_count = ?, last_error = ? WHERE id = ?",
                            (new_retry_count, error_msg, task_id),
                        )
                        await db.commit()
                    else:
                        backoff = min(
                            self.max_backoff_sec,
                            self.base_backoff_sec * (2**retry_count),
                        )
                        jitter = random.uniform(0, 1.0)
                        sleep_time = backoff + jitter
                        logger.info(
                            f"[Worker-{worker_id}] Retrying task ID {task_id} in {sleep_time:.2f} seconds..."
                        )

                        await db.execute(
                            "UPDATE articles SET status = 'pending', retry_count = ?, last_error = ? WHERE id = ?",
                            (new_retry_count, error_msg, task_id),
                        )
                        await db.commit()

                        await asyncio.sleep(sleep_time)
                        task["retry_count"] = new_retry_count
                        await self.queue.put(task)

            finally:
                self.queue.task_done()

    async def start(self, initial_urls: list[str]):
        """Initialize worker infrastructure and launch concurrent worker coroutines."""
        await self.storage.init_db()
        await self.init_schema_extensions()
        await self.indexer.ensure_collection()

        await self.enqueue_urls(initial_urls)

        logger.info(f"Launching {self.concurrency} worker coroutines...")
        workers = [
            asyncio.create_task(self.worker_loop(i)) for i in range(self.concurrency)
        ]

        await self.queue.join()

        self._shutdown_event.set()
        await asyncio.gather(*workers, return_exceptions=True)
        logger.info("All corpus worker tasks completed.")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Durable Corpus Ingestion Worker Queue"
    )
    parser.add_argument("--urls", nargs="+", required=True, help="URLs to ingest")
    parser.add_argument(
        "--concurrency", type=int, default=3, help="Number of concurrent workers"
    )
    args = parser.parse_args()

    worker = LedgerCorpusWorker(concurrency=args.concurrency)
    asyncio.run(worker.start(args.urls))
