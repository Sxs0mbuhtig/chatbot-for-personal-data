from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.corpus.idempotency import IngestionLedger

logger = logging.getLogger("km_lexicon.corpus.worker")

FsmPipelineFn = Callable[[str, str | None], Awaitable[dict[str, Any]] | dict[str, Any]]


class LedgerCorpusWorker:
    """Idempotent corpus payload worker backed by IngestionLedger."""

    def __init__(
        self,
        db_path: str = "chuon_nath_fts.db",
        *,
        ledger: IngestionLedger | None = None,
        fsm_handler: FsmPipelineFn | None = None,
    ) -> None:
        self.db_path = db_path
        self.ledger = ledger if ledger is not None else IngestionLedger(db_path=db_path)
        self.fsm_handler = fsm_handler
        self._initialized = False

    async def initialize(self) -> None:
        """Initializes worker state and underlying ledger tables."""
        await self.init_ledger_worker()
        self._initialized = True

    async def init_ledger_worker(self) -> None:
        """Ensure ledger and FSM state tables are initialized."""
        await self.ledger.init_ledger()
        self._initialized = True

    async def _release_failed_hash(self, content_hash: str) -> None:
        """Best-effort cleanup if downstream pipeline fails after registration."""
        mark_failed = getattr(self.ledger, "mark_failed", None)
        if callable(mark_failed):
            try:
                outcome = mark_failed(content_hash)
                if hasattr(outcome, "__await__"):
                    await outcome
            except (
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
                AttributeError,
            ) as cleanup_err:
                logger.warning(
                    "Failed to release ledger hash '%s' after pipeline error: %s",
                    content_hash,
                    cleanup_err,
                )

    async def process_payload(
        self,
        raw_payload: str,
        source_url: str | None = None,
    ) -> dict[str, Any]:
        """Process incoming payload with SHA-256 idempotency guard."""
        if not isinstance(raw_payload, str) or not raw_payload.strip():
            msg = "raw_payload must be a non-empty string"
            raise ValueError(msg)

        if not self._initialized:
            await self.init_ledger_worker()

        # 1. Compute content hash
        content_hash = self.ledger.compute_hash(raw_payload)

        # 2. Check deduplication ledger
        is_dup, message = await self.ledger.check_and_register(
            content_hash,
            source_url=source_url,
        )
        if is_dup:
            logger.debug(
                "Skipping duplicate payload hash=%s source_url=%s: %s",
                content_hash,
                source_url,
                message,
            )
            return {
                "status": "skipped",
                "reason": message,
                "hash": content_hash,
            }

        # 3. Proceed with FSM pipeline / batch runner ingestion
        try:
            result = await self._run_fsm_pipeline(raw_payload, source_url=source_url)
            return {
                "status": "success",
                "hash": content_hash,
                "result": result,
            }
        except Exception:
            await self._release_failed_hash(content_hash)
            raise

    async def _run_fsm_pipeline(
        self,
        payload: str,
        source_url: str | None = None,
    ) -> dict[str, Any]:
        """Executes configured FSM handler or default ingestion stub."""
        if self.fsm_handler is not None:
            outcome = self.fsm_handler(payload, source_url)
            if hasattr(outcome, "__await__"):
                awaited = await outcome
                return awaited if isinstance(awaited, dict) else {"result": awaited}
            return outcome if isinstance(outcome, dict) else {"result": outcome}

        return {
            "processed_length": len(payload),
            "source_url": source_url,
        }
