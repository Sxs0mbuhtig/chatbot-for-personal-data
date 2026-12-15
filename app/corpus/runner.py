from __future__ import annotations

import argparse
import asyncio
import inspect
import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.corpus.fsm_wired_editor_in_chief import EditorInChiefFSM

# Point 3 levels up from app/corpus/runner.py to project root (km_lexicon/)
ROOT_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

logger = logging.getLogger("km_lexicon.runner")


def _resolve_api_key(api_key: str | None) -> str | None:
    """Resolves explicit API key or falls back to TYPESENSE_API_KEY."""
    if api_key is not None and api_key.strip():
        return api_key.strip()
    env_key = os.getenv("TYPESENSE_API_KEY")
    return env_key.strip() if env_key else None


async def _invoke_fsm(
    urls: list[str],
    *,
    db_path: str,
    batch_size: int,
    api_key: str | None,
) -> Any:
    """Instantiates and executes EditorInChiefFSM across common async entry patterns."""
    fsm = EditorInChiefFSM(
        urls,
        db_path=db_path,
        batch_size=batch_size,
        api_key=api_key,
    )
    if inspect.isawaitable(fsm):
        return await fsm
    if hasattr(fsm, "run") and callable(fsm.run):
        result = fsm.run()
        if inspect.isawaitable(result):
            return await result
        return result
    if callable(fsm):
        result = fsm()
        if inspect.isawaitable(result):
            return await result
        return result
    msg = "EditorInChiefFSM instance is neither awaitable nor callable and has no .run() method"
    raise TypeError(msg)


async def run_pipeline(
    urls: list[str],
    *,
    db_path: str = "km_lexicon.db",
    batch_size: int = 50,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Runs the Khmer corpus ingestion and indexing pipeline via EditorInChiefFSM."""
    cleaned_urls = [u.strip() for u in urls if isinstance(u, str) and u.strip()]
    if not cleaned_urls:
        msg = "At least one non-empty target URL must be provided."
        raise ValueError(msg)
    if batch_size <= 0:
        msg = "batch_size must be greater than 0."
        raise ValueError(msg)

    resolved_key = _resolve_api_key(api_key)
    logger.info(
        "Starting corpus pipeline: urls=%d batch_size=%d db=%s api_key_set=%s",
        len(cleaned_urls),
        batch_size,
        db_path,
        bool(resolved_key),
    )

    result = await _invoke_fsm(
        cleaned_urls,
        db_path=db_path,
        batch_size=batch_size,
        api_key=resolved_key,
    )
    return {
        "status": "completed",
        "url_count": len(cleaned_urls),
        "batch_size": batch_size,
        "db_path": db_path,
        "result": result,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="End-to-End Khmer Corpus Ingestion & Indexing Orchestrator",
    )
    parser.add_argument(
        "--urls",
        nargs="+",
        required=True,
        help="Space-separated list of target URLs to ingest",
    )
    parser.add_argument(
        "--db",
        default="km_lexicon.db",
        help="Path to SQLite staging database",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=50,
        help="Batch size for Typesense indexing",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="Typesense API Key (defaults to TYPESENSE_API_KEY env var)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate CLI arguments and environment configuration without running ingestion",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    cleaned_urls = [u.strip() for u in args.urls if u.strip()]
    if not cleaned_urls:
        logger.error("No valid URLs provided.")
        return 2
    if args.batch_size <= 0:
        logger.error("batch_size must be greater than 0.")
        return 2

    resolved_key = _resolve_api_key(args.api_key)
    if args.dry_run:
        logger.info(
            "Dry run valid: urls=%d batch_size=%d db=%s api_key_set=%s",
            len(cleaned_urls),
            args.batch_size,
            args.db,
            bool(resolved_key),
        )
        return 0

    asyncio.run(
        run_pipeline(
            cleaned_urls,
            db_path=args.db,
            batch_size=args.batch_size,
            api_key=resolved_key,
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
