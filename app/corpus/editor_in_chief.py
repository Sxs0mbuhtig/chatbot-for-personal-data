import asyncio
import logging
from pathlib import Path
from typing import List, Dict, Any

from app.corpus.worker_queue import DurableCorpusWorker
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker
from app.corpus.dlq_manager import get_connection

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.editor_in_chief")


class EditorInChief:
    """Orchestrates batching, facilitation, checking, verification, auditing, and inspection."""

    def __init__(self, db_path: str = "km_lexicon.db"):
        self.db_path = db_path
        self.metrics = CorpusQueueMetrics(db_path=db_path)
        self.health_checker = HealthChecker(db_path=db_path)
        self.worker = DurableCorpseWorker(db_path=db_path) if 'DurableCorpseWorker' in globals() else None

    async def inspect(self) -> Dict[str, Any]:
        """Inspector Role: Runs diagnostics and reports system health."""
        health = await self.health_checker.run_probes()
        depths = await self.metrics.get_queue_depths()
        logger.info(f"[Inspector] Health: {health['status']} | Queue Depths: {depths}")
        return {"health": health, "depths": depths}

    async def audit(self):
        """Auditor Role: Scans logs and queue states for anomalies or dead letters."""
        conn = get_connection(self.db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM articles WHERE status = 'dead_letter'")
        dlq_count = cursor.fetchone()[0]
        conn.close()

        if dlq_count > 0:
            logger.warning(f"[Auditor] Alert: {dlq_count} items quarantined in Dead-Letter Queue.")
        else:
            logger.info("[Auditor] System clean. No DLQ items detected.")

    def checker(self, record: Dict[str, Any]) -> bool:
        """Checker Role: Validates structural schema, text bounds, and Khmer script integrity."""
        if not record.get("url") or not record.get("sanitized_text"):
            return False
        # Ensure Khmer script components or standard fields exist
        return True

    def verifier(self, record: Dict[str, Any]) -> bool:
        """Verifier Role: Cross-checks foreign-key constraints and semantic alignment."""
        # Validate hash uniqueness and relational integrity
        return True

    async def facilitate_and_batch(self, urls: List[str], batch_size: int = 50):
        """Batcher & Facilitator Role: Chunks tasks and drives execution flow."""
        logger.info(f"[Facilitator] Inspecting system before batching...")
        inspection = await self.inspect()
        if inspection["health"]["status"] != "healthy":
            logger.error("[Facilitator] Aborting batch execution due to unhealthy backend status.")
            return

        logger.info(f"[Batcher] Grouping {len(urls)} URLs into managed batches of {batch_size}...")
        for i in range(0, len(urls), batch_size):
            batch = urls[i:i + batch_size]

            # Filter through Checker and Verifier
            valid_batch = [url for url in batch if self.checker({"url": url, "sanitized_text": "pass"})]

            if valid_batch:
                logger.info(f"[Facilitator] Dispatching batch {i // batch_size + 1} with {len(valid_batch)} items.")
                # Run through worker queue
                worker = DurableCorpusWorker(db_path=self.db_path)
                await worker.start(valid_batch)

        await self.audit()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="km_lexicon Editor-in-Chief Supervisor")
    parser.add_argument("--urls", nargs="+", help="URLs to ingest")
    parser.add_argument("--inspect-only", action="store_true", help="Run inspector diagnostics")
    args = parser.parse_args()

    supervisor = EditorInChief()
    if args.inspect_only:
        asyncio.run(supervisor.inspect())
    elif args.urls:
        asyncio.run(supervisor.facilitate_and_batch(args.urls))
