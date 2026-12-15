# app/utils/asyncio_semaphore.py
import asyncio
import json
import logging
import os
from logging.handlers import RotatingFileHandler
from typing import Any

import psutil

# Define custom CONCURRENCY log level (severity 25)
CONCURRENCY_LEVEL = 25
if not hasattr(logging, "CONCURRENCY"):
    logging.addLevelName(CONCURRENCY_LEVEL, "CONCURRENCY")


def _concurrency_log(self, message, *args, **kwargs):
    if self.isEnabledFor(CONCURRENCY_LEVEL):
        self._log(CONCURRENCY_LEVEL, message, args, **kwargs)


if not hasattr(logging.Logger, "concurrency"):
    logging.Logger.concurrency = _concurrency_log

logger = logging.getLogger("km_lexicon.adaptive_worker")


class AdaptiveConcurrencyController:
    """Dynamically adjusts asyncio concurrency limits based on live CPU and memory metrics with dedicated file logging."""

    def __init__(
        self,
        min_concurrency: int = 1,
        max_concurrency: int = 4,
        cpu_threshold: float = 85.0,
        mem_threshold: float = 85.0,
        poll_interval: float = 2.0,
        typesense_client: Any | None = None,
        log_path: str = "/tmp/km_lexicon/concurrency_scaling.log",
    ):
        self.min_concurrency = min_concurrency
        self.max_concurrency = max_concurrency
        self.current_concurrency = max_concurrency
        self.cpu_threshold = cpu_threshold
        self.mem_threshold = mem_threshold
        self.poll_interval = poll_interval
        self.typesense_client = typesense_client
        self.log_path = log_path

        # Initialize dedicated concurrency scaler logger
        self.scaler_logger = self._setup_scaler_logger()

        # Underlying semaphore controlling active batch tasks
        self.semaphore = asyncio.Semaphore(self.current_concurrency)
        self._monitoring_task: asyncio.Task | None = None
        self._is_running = False

    def _setup_scaler_logger(self) -> logging.Logger:
        """Configure rotation-safe file logging for concurrency adjustments."""
        log_dir = os.path.dirname(self.log_path)
        try:
            os.makedirs(log_dir, exist_ok=True, mode=0o755)
        except OSError:
            # Fallback if restricted directory permissions prevent creation
            pass

        scaler_log = logging.getLogger("km_lexicon.concurrency_scaler")
        scaler_log.setLevel(CONCURRENCY_LEVEL)
        scaler_log.propagate = False

        if not scaler_log.handlers:
            try:
                handler = RotatingFileHandler(
                    self.log_path, maxBytes=10 * 1024 * 1024, backupCount=5
                )
                formatter = logging.Formatter(
                    '{"timestamp": "%(asctime)s", "level": "%(levelname)s", "event": "concurrency_adjustment", "message": "%(message)s"}'
                )
                handler.setFormatter(formatter)
                scaler_log.addHandler(handler)
            except (OSError, ValueError, TypeError) as e:
                logger.error(
                    f"Failed to initialize concurrency scaling log handler: {e}"
                )

        return scaler_log

    async def start_monitoring(self):
        """Start the background metrics evaluation loop."""
        if self._is_running:
            return
        self._is_running = True
        self._monitoring_task = asyncio.create_task(self._monitor_loop())

    async def stop_monitoring(self):
        """Gracefully stop the background monitoring loop."""
        self._is_running = False
        if self._monitoring_task:
            self._monitoring_task.cancel()
            try:
                await self._monitoring_task
            except asyncio.CancelledError:
                pass
            self._monitoring_task = None

    async def _monitor_loop(self):
        """Continuously inspect CPU and memory usage to tune concurrency limits."""
        while self._is_running:
            try:
                cpu_usage = psutil.cpu_percent(interval=None)
                mem_usage = psutil.virtual_memory().percent

                target_concurrency = self.current_concurrency

                if cpu_usage > self.cpu_threshold or mem_usage > self.mem_threshold:
                    target_concurrency = max(
                        self.min_concurrency, self.current_concurrency - 1
                    )
                    logger.warning(
                        f"High resource load detected (CPU: {cpu_usage}%, RAM: {mem_usage}%). "
                        f"Scaling concurrency down to {target_concurrency}."
                    )
                elif cpu_usage < (self.cpu_threshold - 25.0) and mem_usage < (
                    self.mem_threshold - 20.0
                ):
                    target_concurrency = min(
                        self.max_concurrency, self.current_concurrency + 1
                    )

                if target_concurrency != self.current_concurrency:
                    old_concurrency = self.current_concurrency
                    diff = target_concurrency - old_concurrency
                    self.current_concurrency = target_concurrency

                    # Emit structured log record to dedicated scaling log file
                    self.scaler_logger.concurrency(
                        f"Concurrency adjusted from {old_concurrency} to {target_concurrency} "
                        f"(CPU: {cpu_usage}%, RAM: {mem_usage}%)"
                    )

                    if diff > 0:
                        for _ in range(diff):
                            self.semaphore.release()
                    else:
                        for _ in range(abs(diff)):
                            await self.semaphore.acquire()

                await asyncio.sleep(self.poll_interval)
            except (OSError, RuntimeError, ValueError) as e:
                logger.error(f"Error in concurrency monitoring loop: {e}")
                await asyncio.sleep(self.poll_interval)

    async def process_single_batch_with_throttle(
        self, batch_documents: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Acquire a dynamically adjusted semaphore permit before executing batch synchronization."""
        async with self.semaphore:
            logger.debug(
                f"Acquired execution permit at concurrency level {self.current_concurrency} for batch of {len(batch_documents)} documents."
            )
            try:
                if self.typesense_client:
                    jsonl_data = "\n".join([json.dumps(doc) for doc in batch_documents])
                    response = self.typesense_client.collections[
                        "omnisense_lexicon"
                    ].documents.import_(
                        jsonl_data.encode("utf-8"),
                        {"batch_size": 100, "action": "upsert"},
                    )
                    return {
                        "status": "success",
                        "imported": len(batch_documents),
                        "response": response,
                        "concurrency": self.current_concurrency,
                    }

                await asyncio.sleep(0.05)
                return {
                    "status": "success",
                    "imported": len(batch_documents),
                    "concurrency": self.current_concurrency,
                }

            except (OSError, RuntimeError, ValueError, TypeError) as e:
                logger.error(f"Throttled batch ingestion failed: {e}")
                return {
                    "status": "error",
                    "reason": str(e),
                    "concurrency": self.current_concurrency,
                }

    async def process_all_batches(
        self, all_batches: list[list[dict[str, Any]]]
    ) -> list[Any]:
        """Dispatch multiple batches concurrently while respecting the dynamic semaphore limits."""
        tasks = [
            self.process_single_batch_with_throttle(batch) for batch in all_batches
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return results
