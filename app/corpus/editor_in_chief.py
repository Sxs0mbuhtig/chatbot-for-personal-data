from __future__ import annotations

import argparse
import asyncio
import logging
import re
from contextlib import closing
from typing import Any

from app.corpus.dlq_manager import get_connection
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker
from app.corpus.worker_queue import LedgerCorpusWorker

try:
    from app.corpus.durable_corpus_worker import DurableCorpusWorker
except ImportError:  # pragma: no cover - optional worker module in lightweight setups
    DurableCorpusWorker = None  # type: ignore[assignment, misc]

logger = logging.getLogger("km_lexicon.editor_in_chief")

KHMER_SCRIPT_RE = re.compile(r"[\u1780-\u17FF]")


class EditorInChief:
    """Orchestrates batching, facilitation, checking, verification, auditing, and inspection."""

    def __init__(self, db_path: str = "km_lexicon.db") -> None:
        self.db_path = db_path
        self.metrics = CorpusQueueMetrics(db_path=db_path)
        self.health_checker = HealthChecker(db_path=db_path)
        self.worker = (
            DurableCorpusWorker(db_path=db_path)
            if DurableCorpusWorker is not None
            else None
        )

    async def inspect(self) -> dict[str, Any]:
        """Inspector Role: Runs diagnostics and reports system health."""
        health = await self.health_checker.run_probes()
        depths = await self.metrics.get_queue_depths()
        status = (
            health.get("status", "unknown") if isinstance(health, dict) else "unknown"
        )
        logger.info("[Inspector] Health: %s | Queue Depths: %s", status, depths)
        return {"health": health, "depths": depths}

    def _query_dlq_count(self) -> int:
        """Executes the DLQ count query with guaranteed connection cleanup."""
        with closing(get_connection(self.db_path)) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM articles WHERE status = 'dead_letter'")
            row = cursor.fetchone()
            return int(row[0]) if row else 0

    async def audit(self) -> int:
        """Auditor Role: Scans logs and queue states for anomalies or dead letters."""
        dlq_count = await asyncio.to_thread(self._query_dlq_count)
        if dlq_count > 0:
            logger.warning(
                "[Auditor] Alert: %d items quarantined in Dead-Letter Queue.", dlq_count
            )
        else:
            logger.info("[Auditor] System clean. No DLQ items detected.")
        return dlq_count

    def checker(self, record: dict[str, Any], *, require_khmer: bool = False) -> bool:
        """Checker Role: Validates structural schema, text bounds, and Khmer script integrity."""
        url = record.get("url")
        text = record.get("sanitized_text")
        if not isinstance(url, str) or not url.strip():
            return False
        if not isinstance(text, str) or not text.strip():
            return False
        return not require_khmer or bool(KHMER_SCRIPT_RE.search(text))

    def verifier(
        self, record: dict[str, Any], seen_urls: set[str] | None = None
    ) -> bool:
        """Verifier Role: Checks URL format/uniqueness and relational prerequisites."""
        url = record.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            return False
        if seen_urls is not None:
            if url in seen_urls:
                return False
            seen_urls.add(url)
        return True

    async def facilitate_and_batch(
        self,
        urls: list[str],
        batch_size: int = 50,
    ) -> dict[str, Any]:
        """Batcher & Facilitator Role: Chunks tasks and drives execution flow."""
        if batch_size <= 0:
            msg = "batch_size must be greater than 0"
            raise ValueError(msg)

        logger.info("[Facilitator] Inspecting system before batching...")
        inspection = await self.inspect()
        health = inspection.get("health", {})
        if not isinstance(health, dict) or health.get("status") != "healthy":
            logger.error(
                "[Facilitator] Aborting batch execution due to unhealthy backend status."
            )
            return {"status": "aborted", "dispatched": 0, "dlq_count": 0}

        seen_urls: set[str] = set()
        dispatched_total = 0
        worker = LedgerCorpusWorker(db_path=self.db_path)

        logger.info(
            "[Batcher] Grouping %d URLs into managed batches of %d...",
            len(urls),
            batch_size,
        )
        for i in range(0, len(urls), batch_size):
            batch = urls[i : i + batch_size]
            valid_batch = [
                url
                for url in batch
                if self.checker({"url": url, "sanitized_text": "pending_ingestion"})
                and self.verifier({"url": url}, seen_urls=seen_urls)
            ]

            if valid_batch:
                batch_num = i // batch_size + 1
                logger.info(
                    "[Facilitator] Dispatching batch %d with %d items.",
                    batch_num,
                    len(valid_batch),
                )
                await worker.start(valid_batch)
                dispatched_total += len(valid_batch)

        dlq_count = await self.audit()
        return {
            "status": "completed",
            "dispatched": dispatched_total,
            "dlq_count": dlq_count,
        }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="km_lexicon Editor-in-Chief Supervisor"
    )
    parser.add_argument("--urls", nargs="+", help="URLs to ingest")
    parser.add_argument(
        "--batch-size", type=int, default=50, help="Batch size for ingestion"
    )
    parser.add_argument(
        "--inspect-only", action="store_true", help="Run inspector diagnostics"
    )
    return parser.parse_args()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args()
    supervisor = EditorInChief()

    if args.inspect_only:
        asyncio.run(supervisor.inspect())
    elif args.urls:
        asyncio.run(
            supervisor.facilitate_and_batch(args.urls, batch_size=args.batch_size)
        )
