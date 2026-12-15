from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from app.corpus.closed_loop_agent import ClosedLoopAgent
from app.corpus.data_validation_gate_engine import DataValidationGate
from app.corpus.fsm_wired_editor_in_chief import EditorInChiefFSM
from app.corpus.metadata_profiler import DatabaseMetadataProfiler

try:
    from watchfiles import awatch

    WATCHFILES_AVAILABLE = True
except ImportError:
    WATCHFILES_AVAILABLE = False

logger = logging.getLogger("km_lexicon.system_worker")


def _resolve_project_root() -> Path:
    here = Path(__file__).resolve()
    if here.parent.name == "corpus" and here.parent.parent.name == "app":
        return here.parent.parent.parent
    if here.parent.name == "corpus":
        return here.parent.parent
    return here.parent


class SystemWorkerDaemon:
    """Unified Autonomous System Worker Daemon for corpus, dbt, Typesense, and health loops."""

    def __init__(
        self,
        db_path: str = "chuon_nath_fts.db",
        poll_interval: int = 30,
        test_interval: int = 1800,
        *,
        command_timeout_s: float = 300.0,
    ) -> None:
        if poll_interval <= 0:
            msg = "poll_interval must be greater than 0"
            raise ValueError(msg)
        if test_interval <= 0:
            msg = "test_interval must be greater than 0"
            raise ValueError(msg)
        if command_timeout_s <= 0:
            msg = "command_timeout_s must be greater than 0"
            raise ValueError(msg)

        self.db_path = db_path
        self.poll_interval = poll_interval
        self.test_interval = test_interval
        self.command_timeout_s = command_timeout_s
        self.project_root = _resolve_project_root()

        # Staging directory for autonomous file drop triggers
        self.staging_dir = self.project_root / "app" / "corpus" / "staging"
        self.staging_dir.mkdir(parents=True, exist_ok=True)

        # Event flag for instant wake-ups from webhooks or file arrivals
        self.wake_event = asyncio.Event()
        self._cycle_lock = asyncio.Lock()
        self.running = False
        self._is_running = False

        self.profiler = DatabaseMetadataProfiler(db_path=db_path)
        self.validator = DataValidationGate()
        self.fsm = EditorInChiefFSM(db_path=db_path)
        self.agent = ClosedLoopAgent(max_iterations=3)

    async def trigger_wake(self, reason: str = "Webhook received") -> None:
        """Externally wake up the daemon to run an immediate data engineering cycle."""
        logger.info("[Daemon] Wake-up signal triggered: %s", reason)
        self.wake_event.set()

    async def watch_staging_directory(self) -> None:
        """Asynchronously monitor the staging bucket for new corpus or dictionary batch arrivals."""
        if not WATCHFILES_AVAILABLE:
            logger.warning(
                "[Daemon] 'watchfiles' package not installed. Staging folder auto-watching disabled.",
            )
            return

        logger.info("[Daemon] Staging watcher active on %s", self.staging_dir)
        try:
            async for changes in awatch(str(self.staging_dir)):
                if not self.running:
                    break
                for change_type, path in changes:
                    logger.info(
                        "[Daemon] Staging file event detected (%s): %s",
                        change_type,
                        path,
                    )
                    await self.trigger_wake(reason=f"File arrival: {Path(path).name}")
        except asyncio.CancelledError:
            logger.debug("[Daemon] Staging watcher cancelled.")
            raise
        except (OSError, RuntimeError, ValueError) as err:
            logger.error("[Daemon] Staging watcher error: %s", err)

    async def send_dead_letter_alert(
        self,
        message: str,
        error_details: str = "",
    ) -> None:
        """Dispatches structured dead-letter alerts for unrecoverable pipeline failures."""
        logger.error("[Dead-Letter Alert]: %s | Details: %s", message, error_details)

    def run_dbt_transformation(self) -> bool:
        """Executes cognate migration, dbt model execution, and dbt tests."""
        logger.info(
            "[Daemon] Triggering regional cognates migration and dbt transformation pipeline...",
        )
        try:
            migration_script = (
                self.project_root / "scripts" / "migrate_regional_cognates.py"
            ).resolve()
            if migration_script.exists():
                subprocess.run(
                    [sys.executable, str(migration_script)],
                    capture_output=True,
                    text=True,
                    check=True,
                    cwd=str(self.project_root),
                    timeout=self.command_timeout_s,
                )
                logger.info(
                    "[Daemon] Regional cognates migration executed successfully."
                )

            run_result = subprocess.run(
                ["dbt", "run", "--select", "regional_cognates_validated"],
                capture_output=True,
                text=True,
                check=True,
                cwd=str(self.project_root),
                timeout=self.command_timeout_s,
            )
            if run_result.stdout:
                logger.info("[dbt run output]:\n%s", run_result.stdout.strip())

            test_result = subprocess.run(
                ["dbt", "test", "--select", "regional_cognates_validated"],
                capture_output=True,
                text=True,
                check=True,
                cwd=str(self.project_root),
                timeout=self.command_timeout_s,
            )
            if test_result.stdout:
                logger.info("[dbt test output]:\n%s", test_result.stdout.strip())
            return True
        except subprocess.CalledProcessError as err:
            logger.error(
                "[Daemon] Pipeline failure (exit=%d):\nStdout: %s\nStderr: %s",
                err.returncode,
                err.stdout,
                err.stderr,
            )
            return False
        except (subprocess.TimeoutExpired, OSError) as err:
            logger.error("[Daemon] Pipeline execution error: %s", err)
            return False

    def run_typesense_sync(self) -> bool:
        """Executes the dbt-to-Typesense synchronization script as a post-hook."""
        logger.info("[Daemon] Triggering dbt-to-Typesense synchronization post-hook...")
        try:
            sync_script = (
                self.project_root / "scripts" / "sync_dbt_to_typesense.py"
            ).resolve()
            if not sync_script.exists():
                logger.error(
                    "[Daemon] Synchronization script not found at %s",
                    sync_script,
                )
                return False

            sync_result = subprocess.run(
                [sys.executable, str(sync_script)],
                capture_output=True,
                text=True,
                check=True,
                cwd=str(self.project_root),
                timeout=self.command_timeout_s,
            )
            if sync_result.stdout:
                logger.info(
                    "[Typesense Sync output]:\n%s",
                    sync_result.stdout.strip(),
                )
            return True
        except subprocess.CalledProcessError as err:
            logger.error(
                "[Daemon] Typesense synchronization failure (exit=%d):\nStdout: %s\nStderr: %s",
                err.returncode,
                err.stdout,
                err.stderr,
            )
            return False
        except (subprocess.TimeoutExpired, OSError) as err:
            logger.error("[Daemon] Typesense synchronization error: %s", err)
            return False

    async def run_pytest_health_check(self) -> bool:
        """Executes pytest test suite programmatically for continuous pipeline health checks."""
        logger.info("[Daemon] Triggering continuous pytest pipeline health check...")
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "pytest",
                "-W",
                "error",
                "-q",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.project_root),
            )
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=self.command_timeout_s,
            )

            if process.returncode == 0:
                logger.info(
                    "[Daemon] Pytest pipeline health check passed successfully."
                )
                return True

            error_output = (stderr or stdout).decode("utf-8", errors="replace").strip()
            logger.error(
                "[Daemon] Pytest health check failed with exit code %s:\n%s",
                process.returncode,
                error_output,
            )
            return False
        except asyncio.CancelledError:
            raise
        except (OSError, RuntimeError, TimeoutError) as err:
            logger.error(
                "[Daemon] Failed to execute pytest health check subprocess: %s",
                err,
            )
            return False

    async def run_cycle(
        self,
        pending_urls: list[str] | None = None,
    ) -> dict[str, Any]:
        """Executes one guarded autonomous data engineering cycle."""
        async with self._cycle_lock:
            started_at = time.monotonic()
            logger.info(
                "[Daemon] Starting automated autonomous data engineering cycle...",
            )
            try:
                profile = await asyncio.to_thread(self.profiler.inspect_schema)

                if not self.validator.validate_profile(profile):
                    error_msg = "Validation gate rejected current database profile."
                    logger.error("[Daemon] %s Aborting cycle.", error_msg)
                    await self.send_dead_letter_alert(error_msg, str(profile))
                    return {"status": "aborted", "reason": error_msg}

                dispatched_count = 0
                if pending_urls:
                    validated_urls = self.validator.validate_batch_records(
                        [{"url": u} for u in pending_urls],
                    )
                    url_list = [
                        item["url"]
                        for item in validated_urls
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
                        await asyncio.to_thread(
                            self.agent.run_with_self_healing,
                            "Sandbox Batch Ingestion & Processing",
                            task_code,
                            {"EditorInChiefFSM": EditorInChiefFSM, "asyncio": asyncio},
                        )

                dbt_success = await asyncio.to_thread(self.run_dbt_transformation)
                if not dbt_success:
                    error_msg = "dbt transformation or test suite reported errors."
                    logger.warning("[Daemon] %s Skipping Typesense sync.", error_msg)
                    await self.send_dead_letter_alert(error_msg)
                    return {
                        "status": "failed",
                        "reason": error_msg,
                        "dispatched_urls": dispatched_count,
                    }

                sync_success = await asyncio.to_thread(self.run_typesense_sync)
                if not sync_success:
                    error_msg = "dbt-to-Typesense synchronization encountered errors."
                    logger.warning("[Daemon] %s", error_msg)
                    await self.send_dead_letter_alert(error_msg)
                    return {
                        "status": "partial",
                        "reason": error_msg,
                        "dispatched_urls": dispatched_count,
                    }

                logger.info(
                    "[Daemon] Typesense synchronized successfully with dbt models.",
                )
                elapsed_s = round(time.monotonic() - started_at, 4)
                logger.info(
                    "[Daemon] Autonomous engineering cycle completed in %.2fs.",
                    elapsed_s,
                )
                return {
                    "status": "completed",
                    "dispatched_urls": dispatched_count,
                    "elapsed_seconds": elapsed_s,
                }

            except asyncio.CancelledError:
                raise
            except (OSError, RuntimeError, ValueError, TypeError) as err:
                error_msg = f"Critical unhandled error during cycle: {err}"
                logger.error("[Daemon] %s", error_msg)
                await self.send_dead_letter_alert(error_msg, str(err))
                return {"status": "failed", "reason": error_msg}

    async def _health_check_loop(self) -> None:
        while self.running:
            try:
                await asyncio.sleep(self.test_interval)
                if not self.running:
                    break
                passed = await self.run_pytest_health_check()
                if not passed:
                    await self.send_dead_letter_alert(
                        "Periodic pytest health check failed.",
                    )
            except asyncio.CancelledError:
                break
            except (OSError, RuntimeError, ValueError, TypeError) as err:
                logger.error("[Daemon] Health check loop error: %s", err)

    async def start_background_loop(self) -> None:
        """Starts the background worker daemon loop with re-start protection."""
        if self._is_running:
            logger.info(
                "SystemWorkerDaemon is already running. Skipping duplicate start.",
            )
            return

        self._is_running = True
        self.running = True

        logger.info("[Daemon] Starting SystemWorkerDaemon background loops...")
        watcher_task = asyncio.create_task(self.watch_staging_directory())
        health_task = asyncio.create_task(self._health_check_loop())
        try:
            while self.running:
                try:
                    await asyncio.wait_for(
                        self.wake_event.wait(),
                        timeout=self.poll_interval,
                    )
                except asyncio.TimeoutError:
                    pass
                finally:
                    self.wake_event.clear()

                if not self.running:
                    break

                await self.run_cycle()
        except asyncio.CancelledError:
            logger.info("[Daemon] Background loop cancelled.")
        except (OSError, RuntimeError, ValueError, TypeError) as err:
            logger.error("[Daemon] Background loop error: %s", err)
        finally:
            self.running = False
            self._is_running = False
            watcher_task.cancel()
            health_task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(
                    watcher_task,
                    health_task,
                    return_exceptions=True,
                )
            logger.info("[Daemon] SystemWorkerDaemon fully stopped.")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    daemon = SystemWorkerDaemon()
    try:
        asyncio.run(daemon.start_background_loop())
    except KeyboardInterrupt:
        logger.info("[Daemon] Shutting down system worker gracefully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
