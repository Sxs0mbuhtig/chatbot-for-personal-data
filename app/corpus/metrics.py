import logging
from pathlib import Path

import aiosqlite
import typesense

logger = logging.getLogger("km_lexicon.metrics")


class CorpusQueueMetrics:
    """In-memory and persistent metrics collector for the corpus worker queue."""

    def __init__(self, db_path: str = "km_lexicon.db"):
        self.db_path = db_path
        self.counters = {
            "processed_total": 0,
            "failed_total": 0,
            "retries_total": 0,
        }
        self.latencies: list[float] = []

    def record_metric_success(self, duration_sec: float):
        self.counters["processed_total"] += 1
        self.latencies.append(duration_sec)
        if len(self.latencies) > 1000:  # Keep rolling window
            self.latencies.pop(0)

    def record_metric_failure(self):
        self.counters["failed_total"] += 1

    def record_retry(self):
        self.counters["retries_total"] += 1

    async def get_queue_depths(self) -> dict[str, int]:
        """Query SQLite staging database for counts of each article status."""
        if not Path(self.db_path).exists():
            return {"pending": 0, "sanitized": 0, "indexed": 0, "dead_letter": 0}

        async with (
            aiosqlite.connect(self.db_path) as db,
            db.execute(
                "SELECT status, COUNT(*) FROM articles GROUP BY status"
            ) as cursor,
        ):
            rows = await cursor.fetchall()
            depths = {row[0]: row[1] for row in rows}
            return {
                "pending": depths.get("pending", 0),
                "sanitized": depths.get("sanitized", 0),
                "indexed": depths.get("indexed", 0),
                "dead_letter": depths.get("dead_letter", 0),
            }

    async def export_prometheus_metrics(self) -> str:
        """Export metrics in Prometheus exposition text format."""
        depths = await self.get_queue_depths()
        avg_latency = (
            sum(self.latencies) / len(self.latencies) if self.latencies else 0.0
        )

        lines = [
            "# HELP corpus_queue_depth Current count of items in queue states",
            "# TYPE corpus_queue_depth gauge",
            f'corpus_queue_depth{{status="pending"}} {depths["pending"]}',
            f'corpus_queue_depth{{status="sanitized"}} {depths["sanitized"]}',
            f'corpus_queue_depth{{status="indexed"}} {depths["indexed"]}',
            f'corpus_queue_depth{{status="dead_letter"}} {depths["dead_letter"]}',
            "# HELP corpus_tasks_processed_total Total successfully indexed documents",
            "# TYPE corpus_tasks_processed_total counter",
            f"corpus_tasks_processed_total {self.counters['processed_total']}",
            "# HELP corpus_tasks_failed_total Total failed documents routed to DLQ",
            "# TYPE corpus_tasks_failed_total counter",
            f"corpus_tasks_failed_total {self.counters['failed_total']}",
            "# HELP corpus_task_duration_seconds Average processing duration",
            "# TYPE corpus_task_duration_seconds gauge",
            f"corpus_task_duration_seconds {avg_latency:.4f}",
        ]
        return "\n".join(lines) + "\n"


class HealthChecker:
    """Performs liveness and readiness probes against database and search backends."""

    def __init__(
        self, db_path: str = "km_lexicon.db", ts_client: typesense.Client | None = None
    ):
        self.db_path = db_path
        self.ts_client = ts_client

    async def check_sqlite(self) -> bool:
        try:
            if not Path(self.db_path).exists():
                return False
            async with (
                aiosqlite.connect(self.db_path) as db,
                db.execute("SELECT 1") as cursor,
            ):
                await cursor.fetchone()
            return True
        except (OSError, RuntimeError, ValueError) as e:
            logger.error(f"SQLite health check failed: {e}")
            return False

    async def check_typesense(self) -> bool:
        if not self.ts_client:
            return False
        try:
            # Typesense health endpoint check
            health = self.ts_client.operations.is_healthy()
            return health
        except (OSError, RuntimeError, ValueError, TypeError) as e:
            logger.error(f"Typesense health check failed: {e}")
            return False

    async def run_probes(self) -> dict:
        sqlite_ok = await self.check_sqlite()
        ts_ok = await self.check_typesense()
        healthy = sqlite_ok and ts_ok
        return {
            "status": "healthy" if healthy else "unhealthy",
            "checks": {
                "sqlite": "ok" if sqlite_ok else "fail",
                "typesense": "ok" if ts_ok else "fail",
            },
        }
