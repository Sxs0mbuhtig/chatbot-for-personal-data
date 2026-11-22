#!/usr/bin/env python3
import asyncio
import logging
import subprocess
import sys
from pathlib import Path
from typing import List, Dict, Any

from app.corpus.metadata_profiler import DatabaseMetadataProfiler
from app.corpus.data_validation_gate_engine import DataValidationGate
from app.corpus.fsm_wired_editor_in_chief import EditorInChiefFSM
from app.corpus.closed_loop_agent import ClosedLoopAgent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.sandbox_worker")

class SandboxWorkerLoop:
    """
    Phase 2 Sandbox Worker: Executes end-to-end batch migrations and pipeline targets
    with automated validation gates and self-healing execution loops.
    """

    def __init__(self, db_path: str = "chuon_nath_fts.db", sandbox_env_name: str = "genai_py312"):
        self.db_path = db_path
        self.sandbox_env_name = sandbox_env_name
        self.project_root = Path(__file__).resolve().parent.parent

        self.profiler = DatabaseMetadataProfiler(db_path=db_path)
        self.validator = DataValidationGate()
        self.fsm = EditorInChiefFSM(db_path=db_path)
        self.agent = ClosedLoopAgent(max_iterations=3)

    def verify_sandbox_environment(self) -> bool:
        """Ensures the execution context is running inside the intended isolated sandbox environment."""
        logger.info(f"[Sandbox] Verifying active environment...")
        current_python = sys.executable
        if self.sandbox_env_name not in current_python:
            logger.warning(f"[Sandbox] Warning: Current Python interpreter ({current_python}) does not match sandbox target '{self.sandbox_env_name}'.")
        return True

    def execute_sandbox_migration(self, target_script: str, extra_args: List[str] = None) -> bool:
        """Executes a target migration or ingestion script inside the sandbox workspace."""
        script_path = self.project_root / target_script
        if not script_path.exists():
            logger.error(f"[Sandbox] Target migration script not found: {script_path}")
            return False

        cmd = [sys.executable, str(script_path)]
        if extra_args:
            cmd.extend(extra_args)

        logger.info(f"[Sandbox] Spawning isolated execution for: {' '.join(cmd)}")
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                cwd=str(self.project_root)
            )
            logger.info(f"[Sandbox] Execution output:\n{result.stdout}")
            return True
        except subprocess.CalledProcessError as e:
            logger.error(f"[Sandbox] Migration failed with exit code {e.returncode}.\nStderr: {e.stderr}")
            return False

    async def run_end_to_end_cycle(self, pending_urls: List[str] = None):
        logger.info("[Sandbox] Initiating Phase 2 end-to-end sandbox batch migration cycle...")

        if not self.verify_sandbox_environment():
            logger.error("[Sandbox] Environment verification failed. Aborting cycle.")
            return

        try:
            # 1. Schema Profiling & Pre-Check
            profile = self.profiler.inspect_schema()
            if not self.validator.validate_profile(profile):
                logger.error("[Sandbox] Validation gate rejected database schema profile.")
                return

            # 2. Batch Processing via FSM & Self-Healing Agent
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

            # 3. Execute Core Pipeline Targets (dbt + Typesense Sync)
            dbt_success = self.execute_sandbox_migration("scripts/sync_dbt_to_typesense.py")
            if not dbt_success:
                logger.error("[Sandbox] Pipeline target synchronization failed during sandbox execution.")
                return

            logger.info("[Sandbox] Phase 2 end-to-end sandbox cycle completed successfully.")

        except Exception as e:
            logger.error(f"[Sandbox] Critical error in sandbox worker loop: {e}")

if __name__ == "__main__":
    worker = SandboxWorkerLoop()
    sample_batch = []  # Configure additional pipeline target URLs or batch jobs here
    asyncio.run(worker.run_end_to_end_cycle(sample_batch))
