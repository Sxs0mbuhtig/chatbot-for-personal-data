from __future__ import annotations

import argparse
import asyncio
import logging
import time

from app.corpus.closed_loop_agent import ClosedLoopAgent
from app.corpus.data_validation_gate_engine import DataValidationGate
from app.corpus.fsm_wired_editor_in_chief import EditorInChiefFSM
from app.corpus.metadata_profiler import DatabaseMetadataProfiler

logger = logging.getLogger("km_lexicon.verify_phase1")


async def run_verification(db_path: str = "chuon_nath_fts.db") -> bool:
    """Runs Phase 1 architecture checks across profiler, validator, FSM, and agent."""
    started_at = time.monotonic()
    logger.info(
        "=== [Verification] Starting Phase 1 Architecture Audit (db=%s) ===", db_path
    )

    # 1. Metadata Profiler
    profiler = DatabaseMetadataProfiler(db_path=db_path)
    profile = await asyncio.to_thread(profiler.inspect_schema)
    if not profile:
        msg = "Profiler failed to return schema metadata."
        raise RuntimeError(msg)
    logger.info("Pillar 1 (Metadata Profiler): PASSED")

    # 2. Validation Gate
    validator = DataValidationGate()
    if not validator.validate_profile(profile):
        msg = "Validation gate rejected database schema profile."
        raise RuntimeError(msg)

    filtered = validator.validate_batch_records(
        [
            {"url": "", "sanitized_text": ""},
            {"english_anchor": "computer", "kh_lemma": "កុំព្យូទ័រ"},
        ],
    )
    if len(filtered) != 1:
        msg = f"Validation gate expected 1 valid record, got {len(filtered)}."
        raise RuntimeError(msg)
    logger.info("Pillar 2 (Validation Gate): PASSED")

    # 3. FSM Orchestrator
    _fsm = EditorInChiefFSM(db_path=db_path)
    logger.info("Pillar 3 (FSM Pipeline): Initialized successfully.")

    # 4. Closed-Loop Self-Healing Agent
    agent = ClosedLoopAgent(max_iterations=1)
    failing_code = "def test(): raise ValueError('Test Error')"
    try:
        agent.run_with_self_healing("Test Task", failing_code, {})
    except RuntimeError:
        logger.info(
            "Pillar 4 (Closed-Loop Agent): Exception intercepted and handled correctly."
        )
    else:
        msg = "ClosedLoopAgent unexpectedly succeeded on failing snippet."
        raise RuntimeError(msg)

    elapsed_s = time.monotonic() - started_at
    logger.info(
        "=== Phase 1 Architecture Verification Complete in %.3fs: ALL SYSTEMS GO ===",
        elapsed_s,
    )
    return True


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verify Phase 1 automated database/corpus engineering components.",
    )
    parser.add_argument(
        "--db",
        default="chuon_nath_fts.db",
        help="Path to SQLite database used by profiler and FSM.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    try:
        asyncio.run(run_verification(db_path=args.db))
    except (OSError, RuntimeError, ValueError, TypeError) as err:
        logger.error("Phase 1 verification failed: %s", err)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
