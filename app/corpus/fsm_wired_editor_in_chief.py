from __future__ import annotations

import argparse
import asyncio
import inspect
import logging
import time
from enum import Enum
from typing import Any

from app.corpus.metadata_profiler import DatabaseMetadataProfiler
from app.corpus.metrics import CorpusQueueMetrics, HealthChecker
from app.corpus.worker_queue import LedgerCorpusWorker

logger = logging.getLogger("km_lexicon.editor_in_chief")


class FSMState(str, Enum):
    """Deterministic states for the Editor-in-Chief orchestration pipeline."""

    INIT = "init"
    PROFILE = "profile"
    VALIDATE = "validate"
    EXECUTE = "execute"
    AUDIT = "audit"
    COMPLETED = "completed"
    FAILED = "failed"


class EditorInChiefFSM:
    """Deterministic FSM Pipeline: Profile -> Validate -> Execute -> Audit."""

    def __init__(
        self,
        db_path: str = "chuon_nath_fts.db",
        *,
        batch_size: int = 50,
    ) -> None:
        if batch_size <= 0:
            msg = "batch_size must be greater than 0"
            raise ValueError(msg)

        self.db_path = db_path
        self.batch_size = batch_size
        self.state: FSMState = FSMState.INIT
        self.profiler = DatabaseMetadataProfiler(db_path=db_path)
        self.health_checker = HealthChecker(db_path=db_path)
        self.metrics = CorpusQueueMetrics(db_path=db_path)
        self._worker: LedgerCorpusWorker | None = None

    def _get_worker(self) -> LedgerCorpusWorker:
        if self._worker is None:
            self._worker = LedgerCorpusWorker(db_path=self.db_path)
        return self._worker

    async def inspect_schema_async(self) -> Any:
        """Runs schema inspection off the event loop when synchronous."""
        if inspect.iscoroutinefunction(self.profiler.inspect_schema):
            return await self.profiler.inspect_schema()
        result = await asyncio.to_thread(self.profiler.inspect_schema)
        if inspect.isawaitable(result):
            return await result
        return result

    @staticmethod
    def _normalize_urls(urls: list[str] | None) -> list[str]:
        if not urls:
            return []
        seen: set[str] = set()
        normalized: list[str] = []
        for raw in urls:
            if not isinstance(raw, str):
                continue
            cleaned = raw.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                normalized.append(cleaned)
        return normalized

    async def run_pipeline(
        self,
        urls: list[str] | None = None,
        *,
        batch_size: int | None = None,
    ) -> dict[str, Any]:
        active_batch_size = batch_size if batch_size is not None else self.batch_size
        if active_batch_size <= 0:
            self.state = FSMState.FAILED
            msg = "batch_size must be greater than 0"
            raise ValueError(msg)

        started_at = time.monotonic()
        cleaned_urls = self._normalize_urls(urls)

        try:
            self.state = FSMState.PROFILE
            logger.info("[FSM Step 1: Profile] Inspecting database metadata...")
            profile_state = await self.inspect_schema_async()

            self.state = FSMState.VALIDATE
            logger.info("[FSM Step 2: Validate] Running structural checks...")
            if not profile_state:
                msg = "Validation failed: Empty schema profile detected."
                raise ValueError(msg)

            self.state = FSMState.EXECUTE
            dispatched = 0
            if cleaned_urls:
                worker = self._get_worker()
                logger.info(
                    "[FSM Step 3: Execute] Processing %d unique URLs in batches of %d...",
                    len(cleaned_urls),
                    active_batch_size,
                )
                for idx in range(0, len(cleaned_urls), active_batch_size):
                    chunk = cleaned_urls[idx : idx + active_batch_size]
                    await worker.start(chunk)
                    dispatched += len(chunk)
            else:
                logger.info(
                    "[FSM Step 3: Execute] No target URLs provided; skipping queue dispatch."
                )

            self.state = FSMState.AUDIT
            logger.info("[FSM Step 4: Audit] Verifying DLQ and metrics...")
            health, depths = await asyncio.gather(
                self.health_checker.run_probes(),
                self.metrics.get_queue_depths(),
            )

            self.state = FSMState.COMPLETED
            elapsed_s = round(time.monotonic() - started_at, 4)
            return {
                "state": self.state.value,
                "dispatched_urls": dispatched,
                "elapsed_seconds": elapsed_s,
                "profile": profile_state,
                "health": health,
                "depths": depths,
            }
        except Exception:
            self.state = FSMState.FAILED
            raise


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FSM-wired Editor-in-Chief")
    parser.add_argument("--urls", nargs="+", help="URLs to process")
    parser.add_argument(
        "--db", default="chuon_nath_fts.db", help="Path to SQLite database"
    )
    parser.add_argument(
        "--batch-size", type=int, default=50, help="Batch size for queue execution"
    )
    parser.add_argument(
        "--inspect-only", action="store_true", help="Run inspector diagnostics"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    fsm = EditorInChiefFSM(db_path=args.db, batch_size=args.batch_size)

    if args.inspect_only:
        asyncio.run(fsm.inspect_schema_async())
        return 0
    if args.urls:
        asyncio.run(fsm.run_pipeline(args.urls))
        return 0

    logger.warning("No action specified. Pass --inspect-only or --urls <url...>.")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
