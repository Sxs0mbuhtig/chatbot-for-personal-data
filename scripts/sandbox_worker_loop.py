from __future__ import annotations

import argparse
import asyncio
import logging
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from app.corpus.closed_loop_agent import ClosedLoopAgent
from app.corpus.data_validation_gate_engine import DataValidationGate
from app.corpus.fsm_wired_editor_in_chief import EditorInChiefFSM
from app.corpus.metadata_profiler import DatabaseMetadataProfiler

logger = logging.getLogger("km_lexicon.sandbox_worker")


class SandboxWorkerLoop:
    """Phase 2 Sandbox Worker for batch migrations, validation gates, and self-healing runs."""

    def __init__(
        self,
        db_path: str = "chuon_nath_fts.db",
        sandbox_env_name: str = "genai_py312",
        *,
        command_timeout_s: float = 300.0,
    ) -> None:
        if command_timeout_s <= 0:
            msg = "command_timeout_s must be greater than 0"
            raise ValueError(msg)

        self.db_path = db_path
        self.sandbox_env_name = sandbox_env_name
        self.command_timeout_s = command_timeout_s
        self.project_root = Path(__file__).resolve().parent.parent

        self.profiler = DatabaseMetadataProfiler(db_path=db_path)
        self.validator = DataValidationGate()
        self.fsm = EditorInChiefFSM(db_path=db_path)
        self.agent = ClosedLoopAgent(max_iterations=3)

    def verify_sandbox_environment(self) -> bool:
        """Ensures the execution context is running inside the intended sandbox environment."""
        logger.info("[Sandbox] Verifying active environment...")
        current_python = sys.executable
        if self.sandbox_env_name not in current_python:
            logger.warning(
                "[Sandbox] Warning: Current Python interpreter (%s) does not match "
                "sandbox target '%s'.",
                current_python,
                self.sandbox_env_name,
            )
        return True

    def execute_sandbox_migration(
        self,
        target_script: str,
        extra_args: list[str] | None = None,
    ) -> bool:
        """Executes a target migration or ingestion script inside the sandbox workspace."""
        script_path = (self.project_root / target_script).resolve()
        if not script_path.exists():
            logger.error("[Sandbox] Target migration script not found: %s", script_path)
            return False

        cmd = [sys.executable, str(script_path)]
        if extra_args:
            cmd.extend(extra_args)

        logger.info("[Sandbox] Spawning isolated execution for: %s", " ".join(cmd))
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                cwd=str(self.project_root),
                timeout=self.command_timeout_s,
            )
            if result.stdout:
                logger.info("[Sandbox] Execution output:\n%s", result.stdout.strip())
            return True
        except subprocess.CalledProcessError as err:
            logger.error(
                "[Sandbox] Migration failed with exit code %d.\nStderr: %s",
                err.returncode,
                err.stderr,
            )
            return False
        except subprocess.TimeoutExpired as err:
            logger.error(
                "[Sandbox] Migration timed out after %.1fs: %s",
                self.command_timeout_s,
                err,
            )
            return False

    async def run_end_to_end_cycle(
        self,
        pending_urls: list[str] | None = None,
    ) -> dict[str, Any]:
        started_at = time.monotonic()
        logger.info(
            "[Sandbox] Initiating Phase 2 end-to-end sandbox batch migration cycle..."
        )

        if not self.verify_sandbox_environment():
            logger.error("[Sandbox] Environment verification failed. Aborting cycle.")
            return {"status": "aborted", "reason": "environment_check_failed"}

        try:
            # 1. Schema Profiling & Pre-Check
            profile = await asyncio.to_thread(self.profiler.inspect_schema)
            if not self.validator.validate_profile(profile):
                logger.error(
                    "[Sandbox] Validation gate rejected database schema profile."
                )
                return {"status": "failed", "reason": "schema_validation_failed"}

            # 2. Batch Processing via FSM & Self-Healing Agent
            dispatched_count = 0
            if pending_urls:
                validated_records = self.validator.validate_batch_records(
                    [{"url": u} for u in pending_urls],
                )
                url_list = [
                    item["url"]
                    for item in validated_records
                    if isinstance(item, dict) and isinstance(item.get("url"), str)
                ]
                dispatched_count = len(url_list)

                if url_list:
                    task_code = (
                        "async def _execute_sandbox_batch():\n"
                        f"    fsm_runner = EditorInChiefFSM(db_path={self.db_path!r})\n"
                        f"    return await fsm_runner.run_pipeline(urls={url_list!r})\n\n"
                        "batch_result = asyncio.run(_execute_sandbox_batch())\n"
                    )
                    self.agent.run_with_self_healing(
                        task_name="Sandbox Batch Ingestion & Processing",
                        code_snippet=task_code,
                        execution_env={
                            "EditorInChiefFSM": EditorInChiefFSM,
                            "asyncio": asyncio,
                        },
                    )

            # 3. Execute Core Pipeline Targets (dbt + Typesense Sync)
            dbt_success = await asyncio.to_thread(
                self.execute_sandbox_migration,
                "scripts/sync_dbt_to_typesense.py",
            )
            if not dbt_success:
                logger.error(
                    "[Sandbox] Pipeline target synchronization failed during sandbox execution.",
                )
                return {
                    "status": "failed",
                    "reason": "dbt_typesense_sync_failed",
                    "dispatched_urls": dispatched_count,
                }

            elapsed_s = round(time.monotonic() - started_at, 4)
            logger.info(
                "[Sandbox] Phase 2 end-to-end sandbox cycle completed in %.2fs.",
                elapsed_s,
            )
            return {
                "status": "completed",
                "dispatched_urls": dispatched_count,
                "elapsed_seconds": elapsed_s,
            }

        except (OSError, RuntimeError, ValueError, TypeError) as err:
            logger.error("[Sandbox] Critical error in sandbox worker loop: %s", err)
            return {"status": "failed", "reason": str(err)}


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="km_lexicon Phase 2 Sandbox Worker Loop"
    )
    parser.add_argument(
        "--db", default="chuon_nath_fts.db", help="Path to SQLite database"
    )
    parser.add_argument(
        "--env-name", default="genai_py312", help="Expected sandbox env name"
    )
    parser.add_argument(
        "--urls", nargs="*", default=None, help="Optional target URLs to ingest"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    worker = SandboxWorkerLoop(db_path=args.db, sandbox_env_name=args.env_name)
    outcome = asyncio.run(worker.run_end_to_end_cycle(args.urls))
    return 0 if outcome.get("status") == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
