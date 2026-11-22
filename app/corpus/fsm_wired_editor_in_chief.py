#!/usr/bin/env python3
import asyncio
import logging
from typing import Dict, Any, List

from app.corpus.metadata_profiler import DatabaseMetadataProfiler
from app.corpus.worker_queue import DurableCorpusWorker
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.editor_in_chief")

class EditorInChiefFSM:
    """Deterministic FSM Pipeline: Profile -> Validate -> Execute -> Audit."""

    def __init__(self, db_path: str = "chuon_nath_fts.db"):
        self.db_path = db_path
        self.profiler = DatabaseMetadataProfiler(db_path=db_path)
        self.health_checker = HealthChecker(db_path=db_path)
        self.metrics = CorpusQueueMetrics(db_path=db_path)

    async def run_pipeline(self, urls: List[str] = None) -> Dict[str, Any]:
        logger.info("[FSM Step 1: Profile] Inspecting database metadata...")
        profile_state = self.profiler.inspect_schema()

        logger.info("[FSM Step 2: Validate] Running structural checks...")
        if not profile_state:
            raise ValueError("Validation failed: Empty schema profile detected.")

        logger.info("[FSM Step 3: Execute] Processing batch queues...")
        if urls:
            worker = DurableCorpusWorker(db_path=self.db_path)
            await worker.start(urls)

        logger.info("[FSM Step 4: Audit] Verifying DLQ and metrics...")
        health = await self.health_checker.run_probes()
        depths = await self.metrics.get_queue_depths()

        return {"profile": profile_state, "health": health, "depths": depths}

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="FSM-wired Editor-in-Chief")
    parser.add_argument("--urls", nargs="+", help="URLs to process")
    parser.add_argument("--inspect-only", action="store_true", help="Run inspector diagnostics")
    args = parser.parse_args()

    fsm = EditorInChiefFSM()
    if args.inspect_only:
        import asyncio
        asyncio.run(fsm.profiler.inspect_schema())
    elif args.urls:
        asyncio.run(fsm.run_pipeline(args.urls))
