#!/usr/bin/env python3
import os
import asyncio
import logging
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from app.corpus.metadata_profiler import DatabaseMetadataProfiler
from app.corpus.data_validation_gate_engine import DataValidationGate
from app.corpus.fsm_wired_editor_in_chief import EditorInChiefFSM
from app.corpus.closed_loop_agent import ClosedLoopAgent

try:
    from watchfiles import awatch
    WATCHFILES_AVAILABLE = True
except ImportError:
    WATCHFILES_AVAILABLE = False

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.system_worker")

class SystemWorkerDaemon:
    """
    Unified Autonomous System Worker Daemon: Orchestrates database profiling, validation gates,
    FSM batch execution, dbt transformations, Typesense synchronization, sandbox migrations,
    continuous pytest health checks, event-driven webhooks, staging bucket file watchers,
    and dead-letter alerting.
    """

    def __init__(self, db_path: str = "chuon_nath_fts.db", poll_interval: int = 30, test_interval: int = 1800):
        self.db_path = db_path
        self.poll_interval = poll_interval
        self.test_interval = test_interval
        self.project_root = Path(__file__).resolve().parent.parent if Path(__file__).resolve().parent.name == "corpus" else Path(__file__).resolve().parent

        # Staging directory for autonomous file drop triggers
        self.staging_dir = self.project_root / "app" / "corpus" / "staging"
        self.staging_dir.mkdir(parents=True, exist_ok=True)

        # Event flag for instant wake-ups from webhooks or file arrivals
        self.wake_event = asyncio.Event()
        self.running = False
        self._is_running = False

        self.profiler = DatabaseMetadataProfiler(db_path=db_path)
        self.validator = DataValidationGate()
        self.fsm = EditorInChiefFSM(db_path=db_path)
        self.agent = ClosedLoopAgent(max_iterations=3)

    async def trigger_wake(self, reason: str = "Webhook received"):
        """Externally wake up the daemon to run an immediate data engineering cycle."""
        logger.info(f"[Daemon] Wake-up signal triggered: {reason}")
        self.wake_event.set()

    async def watch_staging_directory(self):
        """Asynchronously monitor the staging bucket for new corpus or dictionary batch arrivals."""
        if not WATCHFILES_AVAILABLE:
            logger.warning("[Daemon] 'watchfiles' package not installed. Staging folder auto-watching disabled.")
            return

        logger.info(f"[Daemon] Staging watcher active on {self.staging_dir}")
        try:
            async for changes in awatch(str(self.staging_dir)):
                if not self.running:
                    break
                for change_type, path in changes:
                    logger.info(f"[Daemon] Staging file event detected ({change_type}): {path}")
                    await self.trigger_wake(reason=f"File arrival: {Path(path).name}")
        except Exception as e:
            logger.error(f"[Daemon] Staging watcher error: {e}")

    async def send_dead_letter_alert(self, message: str, error_details: str = ""):
        """Dispatches structured dead-letter alerts for unrecoverable pipeline failures."""
        logger.error(f"[Dead-Letter Alert]: {message} | Details: {error_details}")

    def run_dbt_transformation(self) -> bool:
        """Executes cognate database migration/seeding, dbt model execution, and tests."""
        logger.info("[Daemon] Triggering regional cognates migration and dbt transformation pipeline...")
        try:
            migration_script = self.project_root / "scripts" / "migrate_regional_cognates.py"
            if migration_script.exists():
                subprocess.run(
                    [sys.executable, str(migration_script)],
                    capture_output=True, text=True, check=True, cwd=str(self.project_root)
                )
                logger.info("[Daemon] Regional cognates migration executed successfully.")

            run_result = subprocess.run(
                ["dbt", "run", "--select", "regional_cognates_validated"],
                capture_output=True, text=True, check=True, cwd=str(self.project_root)
            )
            logger.info(f"[dbt run output]:\n{run_result.stdout}")

            test_result = subprocess.run(
                ["dbt", "test", "--select", "regional_cognates_validated"],
                capture_output=True, text=True, check=True, cwd=str(self.project_root)
            )
            logger.info(f"[dbt test output]:\n{test_result.stdout}")
            return True
        except subprocess.CalledProcessError as e:
            logger.error(f"[Daemon] Pipeline failure:\nStdout: {e.stdout}\nStderr: {e.stderr}")
            return False

    def run_typesense_sync(self) -> bool:
        """Executes the dbt-to-Typesense synchronization script as a post-hook."""
        logger.info("[Daemon] Triggering dbt-to-Typesense synchronization post-hook...")
        try:
            sync_script = self.project_root / "scripts" / "sync_dbt_to_typesense.py"
            if not sync_script.exists():
                logger.error(f"[Daemon] Synchronization script not found at {sync_script}")
                return False

            sync_result = subprocess.run(
                [sys.executable, str(sync_script)],
                capture_output=True, text=True, check=True, cwd=str(self.project_root)
            )
            logger.info(f"[Typesense Sync output]:\n{sync_result.stdout}")
            return True
        except subprocess.CalledProcessError as e:
            logger.error(f"[Daemon] Typesense synchronization failure:\nStdout: {e.stdout}\nStderr: {e.stderr}")
            return False

    async def run_pytest_health_check(self) -> bool:
        """Executes pytest test suite programmatically for continuous pipeline health verification."""
        logger.info("[Daemon] Triggering continuous pytest pipeline health check...")
        try:
            process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "pytest", "-W", "error", "-q",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.project_root)
            )
            stdout, stderr = await process.communicate()

            if process.returncode == 0:
                logger.info("[Daemon] Pytest pipeline health check passed successfully.")
                return True
            else:
                error_output = stderr.decode() or stdout.decode()
                logger.error(f"[Daemon] Pytest health check failed with exit code {process.returncode}:\n{error_output}")
                return False
        except Exception as e:
            logger.error(f"[Daemon] Failed to execute pytest health check subprocess: {e}")
            return False

    async def run_cycle(self, pending_urls: Optional[List[str]] = None):
        logger.info("[Daemon] Starting automated Phase 3 autonomous data engineering cycle...")
        try:
            profile = self.profiler.inspect_schema()

            if not self.validator.validate_profile(profile):
                error_msg = "Validation gate rejected current database profile."
                logger.error(f"[Daemon] {error_msg} Aborting cycle.")
                await self.send_dead_letter_alert(error_msg, str(profile))
                return

            if pending_urls:
                validated_urls = self.validator.validate_batch_records([{"url": u} for u in pending_urls])
                url_list = [item["url"] for item in validated_urls]

                task_code = f"""
async def execute_sandbox_batch():
    fsm_runner = EditorInChiefFSM(db_path="{self.db_path}")
    await fsm_runner.run_pipeline(urls={url_list})
"""
                self.agent.run_with_self_healing(
                    task_name="Sandbox Batch Ingestion & Processing",
                    code_snippet=task_code,
                    execution_env={"EditorInChiefFSM": EditorInChiefFSM, "asyncio": asyncio}
                )

            dbt_success = self.run_dbt_transformation()
            if not dbt_success:
                error_msg = "dbt transformation or test suite reported errors."
                logger.warning(f"[Daemon] {error_msg} Skipping Typesense sync.")
                await self.send_dead_letter_alert(error_msg)
                return

            sync_success = self.run_typesense_sync()
            if not sync_success:
                error_msg = "dbt-to-Typesense synchronization encountered errors."
                logger.warning(f"[Daemon] {error_msg}")
                await self.send_dead_letter_alert(error_msg)
            else:
                logger.info("[Daemon] Typesense synchronized successfully with dbt models.")

            logger.info("[Daemon] Autonomous engineering cycle completed successfully.")

        except Exception as e:
            error_msg = f"Critical unhandled error during cycle: {e}"
            logger.error(f"[Daemon] {error_msg}")
            await self.send_dead_letter_alert(error_msg, str(e))

    async def _health_check_loop(self):
        while self.running:
            try:
                await asyncio.sleep(self.test_interval)
                if not self.running:
                    break
                passed = await self.run_pytest_health_check()
                if not passed:
                    await self.send_dead_letter_alert("Periodic pytest health check failed.")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"[Daemon] Health check loop error: {e}")

    async def start_background_loop(self):
        """Starts the background worker daemon loop with strict thread re-start protection."""
        if getattr(self, "_is_running", False):
            logger.info("SystemWorkerDaemon is already running. Skipping duplicate start.")
            return

        if hasattr(self, "_thread") and self._thread and self._thread.is_alive():
            return

        self._is_running = True
        self.running = True

        logger.info("[Daemon] Starting SystemWorkerDaemon background loops...")
        watcher_task = asyncio.create_task(self.watch_staging_directory())
        health_task = asyncio.create_task(self._health_check_loop())
        try:
            while self.running:
                try:
                    # Wait for poll interval or instant wake-up event
                    await asyncio.wait_for(self.wake_event.wait(), timeout=self.poll_interval)
                except asyncio.TimeoutError:
                    pass  # Normal poll interval elapsed
                finally:
                    self.wake_event.clear()

                if not self.running:
                    break

                await self.run_cycle()
        except asyncio.CancelledError:
            logger.info("[Daemon] Background loop cancelled.")
        except Exception as e:
            logger.error(f"[Daemon] Background loop error: {e}")
        finally:
            self.running = False
            self._is_running = False
            watcher_task.cancel()
            health_task.cancel()
            await asyncio.gather(watcher_task, health_task, return_exceptions=True)
            logger.info("[Daemon] SystemWorkerDaemon fully stopped.")

if __name__ == "__main__":
    daemon = SystemWorkerDaemon()
    try:
        asyncio.run(daemon.start_background_loop())
    except KeyboardInterrupt:
        logger.info("[Daemon] Shutting down system worker gracefully.")
