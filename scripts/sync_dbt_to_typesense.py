from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import subprocess
from collections.abc import Iterable, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

logger = logging.getLogger("km_lexicon.dbt_to_typesense")

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

DEFAULT_DB_PATH = Path(
    os.getenv("CORPUS_DB_PATH") or os.getenv("DB_PATH") or "chuon_nath_fts.db",
)
DEFAULT_TYPESENSE_HOST = os.getenv("TYPESENSE_HOST", "http://localhost:8108").rstrip(
    "/"
)
DEFAULT_API_KEY = os.getenv("TYPESENSE_API_KEY", "").strip()
DEFAULT_COLLECTION_NAME = os.getenv("TYPESENSE_COLLECTION", "omnisense_lexicon").strip()
DEFAULT_BATCH_SIZE = 500


class TypesenseSyncError(RuntimeError):
    """Raised when dbt materialization or Typesense synchronization fails."""


def _iter_chunks(
    items: Sequence[str],
    batch_size: int,
) -> Iterable[Sequence[str]]:
    size = max(1, int(batch_size))
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _build_document(row: sqlite3.Row) -> dict[str, Any]:
    kh_lemma = str(row["kh_lemma"] or "")
    row_id = int(row["id"])
    raw_conf = row["confidence_score"]
    confidence = float(1.0 if raw_conf is None else raw_conf)
    return {
        "id": f"cog_{row_id}",
        "headword": kh_lemma,
        "norm_headword": kh_lemma,
        "english_anchor": str(row["english_anchor"] or ""),
        "kh_lemma": kh_lemma,
        "th_lemma": str(row["th_lemma"] or ""),
        "lo_lemma": str(row["lo_lemma"] or ""),
        "vi_lemma": str(row["vi_lemma"] or ""),
        "cognate_type": str(row["cognate_type"] or "unknown"),
        "confidence_score": confidence,
        "sort_index": row_id,
    }


def ensure_collection_exists(
    session: requests.Session,
    *,
    host: str = DEFAULT_TYPESENSE_HOST,
    api_key: str = DEFAULT_API_KEY,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    timeout_s: float = 10.0,
) -> None:
    """Ensures the target Typesense collection exists, creating it from schema.json if absent."""
    headers = {"X-TYPESENSE-API-KEY": api_key}
    res = session.get(
        f"{host}/collections/{collection_name}",
        headers=headers,
        timeout=timeout_s,
    )

    if res.status_code == 200:
        logger.info(
            "[Sync] Collection '%s' already exists. Preserving existing records.",
            collection_name,
        )
        return

    logger.info(
        "[Sync] Creating collection '%s' from local schema.json...",
        collection_name,
    )
    schema_path = ROOT_DIR / "schema.json"
    if not schema_path.is_file():
        msg = f"schema.json not found at {schema_path}"
        raise FileNotFoundError(msg)

    schema_data = json.loads(schema_path.read_text(encoding="utf-8"))
    create_res = session.post(
        f"{host}/collections",
        headers={**headers, "Content-Type": "application/json"},
        json=schema_data,
        timeout=timeout_s,
    )
    if not create_res.ok:
        logger.error(
            "[Sync] Schema creation failed (%d): %s",
            create_res.status_code,
            create_res.text,
        )
        create_res.raise_for_status()

    logger.info("[Sync] Collection '%s' created successfully.", collection_name)


def _fetch_validated_cognates(db_path: Path) -> list[sqlite3.Row]:
    resolved_db = db_path.resolve()
    with closing(sqlite3.connect(str(resolved_db))) as sqlite_conn:
        sqlite_conn.row_factory = sqlite3.Row
        sqlite_conn.execute("PRAGMA busy_timeout = 5000")
        cursor = sqlite_conn.cursor()
        cursor.execute(
            """
            SELECT
                id,
                english_anchor,
                kh_lemma,
                th_lemma,
                lo_lemma,
                vi_lemma,
                cognate_type,
                confidence_score
            FROM regional_cognates_validated
            """,
        )
        return cursor.fetchall()


def sync_dbt_to_typesense(
    *,
    db_path: Path = DEFAULT_DB_PATH,
    host: str = DEFAULT_TYPESENSE_HOST,
    api_key: str = DEFAULT_API_KEY,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    batch_size: int = DEFAULT_BATCH_SIZE,
    run_dbt: bool = True,
    request_timeout_s: float = 30.0,
) -> int:
    """Materializes dbt cognates and upserts them into Typesense in batches."""
    if not api_key:
        msg = "TYPESENSE_API_KEY is not configured."
        raise TypesenseSyncError(msg)

    normalized_host = host.rstrip("/")
    effective_batch_size = max(1, int(batch_size))

    try:
        if run_dbt:
            logger.info("[Sync] Triggering dbt model materialization...")
            subprocess.run(
                ["dbt", "run", "--select", "regional_cognates_validated"],
                check=True,
                capture_output=True,
                text=True,
                cwd=str(ROOT_DIR),
            )

        with requests.Session() as session:
            ensure_collection_exists(
                session,
                host=normalized_host,
                api_key=api_key,
                collection_name=collection_name,
                timeout_s=min(request_timeout_s, 15.0),
            )

            rows = _fetch_validated_cognates(db_path)
            json_lines = [
                json.dumps(_build_document(row), ensure_ascii=False) for row in rows
            ]

            import_url = (
                f"{normalized_host}/collections/{collection_name}/documents/import"
                "?action=upsert"
            )
            import_headers = {
                "X-TYPESENSE-API-KEY": api_key,
                "Content-Type": "text/plain; charset=utf-8",
            }

            total_imported = 0
            for chunk in _iter_chunks(json_lines, effective_batch_size):
                payload = "\n".join(chunk)
                response = session.post(
                    import_url,
                    headers=import_headers,
                    data=payload.encode("utf-8"),
                    timeout=request_timeout_s,
                )
                response.raise_for_status()
                total_imported += len(chunk)

            logger.info(
                "[Sync] Successfully synchronized %d record(s) to '%s'.",
                total_imported,
                collection_name,
            )
            return total_imported
    except (
        subprocess.CalledProcessError,
        sqlite3.Error,
        requests.RequestException,
        OSError,
        ValueError,
        TypeError,
    ) as exc:
        logger.error("[Sync] Synchronization failed: %s", exc)
        msg = f"Failed to synchronize dbt models to Typesense: {exc}"
        raise TypesenseSyncError(msg) from exc


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Synchronize validated regional cognates from dbt/SQLite to Typesense.",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to SQLite database containing regional_cognates_validated.",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_TYPESENSE_HOST,
        help="Typesense base URL.",
    )
    parser.add_argument(
        "--collection",
        default=DEFAULT_COLLECTION_NAME,
        help="Target Typesense collection name.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help="Number of JSONL documents per Typesense import request.",
    )
    parser.add_argument(
        "--skip-dbt",
        action="store_true",
        help="Skip running `dbt run` before querying SQLite.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    try:
        sync_dbt_to_typesense(
            db_path=args.db_path,
            host=args.host,
            collection_name=args.collection,
            batch_size=args.batch_size,
            run_dbt=not args.skip_dbt,
        )
        return 0
    except TypesenseSyncError:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
