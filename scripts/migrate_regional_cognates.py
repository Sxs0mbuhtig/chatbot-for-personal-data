from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from contextlib import closing
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger("km_lexicon.migration")

DEFAULT_DB_PATH = os.environ.get("CORPUS_DB_PATH", "chuon_nath_fts.db")
DEFAULT_BATCH_SIZE = 500
VALID_COGNATE_TYPES = frozenset(
    {"loanword", "inherited", "calque", "semantic_parallel"}
)

COGNATE_ROW = tuple[str, str | None, str | None, str | None, str | None, str, float]

INITIAL_COGNATES: list[COGNATE_ROW] = [
    ("computer", "កុំព្យូទ័រ", "คอมพิวเตอร์", "ຄອມພິວເຕີ", "máy tính", "loanword", 1.0),
    ("telephone", "ទូរស័ព្ទ", "โทรศัพท์", "ໂທລະສັບ", "điện thoại", "loanword", 1.0),
    ("hospital", "មន្ទីរពេទ្យ", "โรงพยาบาล", "ໂຮງໝໍ", "bệnh viện", "calque", 0.9),
    ("market", "ផ្សារ", "ตลาด", "ຕະຫຼາດ", "chợ", "inherited", 0.95),
]


def _load_khmer_normalizer() -> Callable[[str], str]:
    try:
        from variant_generator import (
            normalize_khmer_query,  # type: ignore[import-not-found]
        )

        if callable(normalize_khmer_query):

            @lru_cache(maxsize=65536)
            def _cached_variant_norm(text: str) -> str:
                return str(normalize_khmer_query(text))

            return _cached_variant_norm
    except ImportError:
        pass

    @lru_cache(maxsize=65536)
    def _cached_nfc_norm(text: str) -> str:
        return unicodedata.normalize("NFC", text)

    return _cached_nfc_norm


_normalize_khmer = _load_khmer_normalizer()


@lru_cache(maxsize=65536)
def _normalize_nfc_cached(text: str) -> str:
    return unicodedata.normalize("NFC", text)


class MigrationError(RuntimeError):
    """Raised when regional cognate schema migration or seeding fails."""


def _clean_text(value: object, *, is_khmer: bool = False) -> str | None:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    normalized = _normalize_khmer(raw) if is_khmer else _normalize_nfc_cached(raw)
    cleaned = normalized.strip()
    return cleaned or None


def _normalize_row(row: Sequence[object]) -> COGNATE_ROW:
    if len(row) != 7:
        msg = f"Expected 7 cognate fields, got {len(row)}: {row!r}"
        raise ValueError(msg)

    anchor_raw, kh_raw, th_raw, lo_raw, vi_raw, cog_type_raw, conf_raw = row
    anchor = _clean_text(anchor_raw, is_khmer=False)
    if not anchor:
        msg = "english_anchor must be a non-empty string"
        raise ValueError(msg)

    cognate_type = str(cog_type_raw or "").strip()
    if cognate_type not in VALID_COGNATE_TYPES:
        msg = (
            f"Invalid cognate_type {cognate_type!r}; "
            f"expected one of {sorted(VALID_COGNATE_TYPES)}"
        )
        raise ValueError(msg)

    try:
        confidence = float(1.0 if conf_raw is None else conf_raw)
    except (TypeError, ValueError) as exc:
        msg = f"Invalid confidence_score: {conf_raw!r}"
        raise ValueError(msg) from exc

    if not (0.0 <= confidence <= 1.0):
        msg = f"confidence_score out of range [0.0, 1.0]: {confidence}"
        raise ValueError(msg)

    return (
        anchor,
        _clean_text(kh_raw, is_khmer=True),
        _clean_text(th_raw, is_khmer=False),
        _clean_text(lo_raw, is_khmer=False),
        _clean_text(vi_raw, is_khmer=False),
        cognate_type,
        confidence,
    )


def _deduplicate_rows(rows: Iterable[COGNATE_ROW]) -> list[COGNATE_ROW]:
    deduped: dict[tuple[str, str], COGNATE_ROW] = {}
    for row in rows:
        key = (row[0].lower(), row[5])
        existing = deduped.get(key)
        if existing is None or row[6] >= existing[6]:
            deduped[key] = row
    return list(deduped.values())


def load_seed_rows(seed_json_path: str | Path | None = None) -> list[COGNATE_ROW]:
    rows: list[COGNATE_ROW] = [_normalize_row(r) for r in INITIAL_COGNATES]

    if seed_json_path:
        path = Path(seed_json_path)
        if not path.is_file():
            msg = f"Seed JSON file not found: {path}"
            raise FileNotFoundError(msg)
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            msg = f"Expected JSON list in {path}, got {type(payload).__name__}"
            raise ValueError(msg)

        for idx, item in enumerate(payload):
            if isinstance(item, dict):
                rows.append(
                    _normalize_row(
                        (
                            item.get("english_anchor"),
                            item.get("kh_lemma"),
                            item.get("th_lemma"),
                            item.get("lo_lemma"),
                            item.get("vi_lemma"),
                            item.get("cognate_type"),
                            item.get("confidence_score", 1.0),
                        ),
                    ),
                )
            elif isinstance(item, (list, tuple)):
                rows.append(_normalize_row(item))
            else:
                msg = f"Unsupported seed record at index {idx}: {type(item).__name__}"
                raise TypeError(msg)

    return _deduplicate_rows(rows)


def _iter_chunks(
    items: Sequence[COGNATE_ROW],
    batch_size: int,
) -> Iterable[Sequence[COGNATE_ROW]]:
    size = max(1, int(batch_size))
    for start in range(0, len(items), size):
        yield items[start : start + size]


def configure_sync_sqlite_connection(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA cache_size = -65536")
    conn.execute("PRAGMA temp_store = MEMORY")


def _apply_schema_and_indexes(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS regional_cognates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            english_anchor TEXT NOT NULL,
            kh_lemma TEXT,
            th_lemma TEXT,
            lo_lemma TEXT,
            vi_lemma TEXT,
            cognate_type TEXT NOT NULL CHECK(
                cognate_type IN ('loanword', 'inherited', 'calque', 'semantic_parallel')
            ),
            confidence_score REAL NOT NULL DEFAULT 1.0 CHECK(
                confidence_score >= 0.0 AND confidence_score <= 1.0
            ),
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
    )
    cursor.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_regional_anchor_type
        ON regional_cognates(LOWER(english_anchor), cognate_type)
        """,
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_regional_kh ON regional_cognates(kh_lemma)",
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_regional_th ON regional_cognates(th_lemma)",
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_regional_lo ON regional_cognates(lo_lemma)",
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_regional_vi ON regional_cognates(vi_lemma)",
    )


def run_migration(
    db_path: str | Path = DEFAULT_DB_PATH,
    seed_json_path: str | Path | None = None,
    seed_rows: Iterable[Sequence[object]] | None = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    *,
    dry_run: bool = False,
) -> int:
    started_at = time.perf_counter()
    resolved_path = Path(db_path)

    rows_to_seed = (
        _deduplicate_rows(_normalize_row(r) for r in seed_rows)
        if seed_rows is not None
        else load_seed_rows(seed_json_path)
    )

    effective_batch_size = max(1, int(batch_size))
    if dry_run:
        logger.info(
            "Dry run on '%s': validated %d unique cognate row(s) (batch_size=%d).",
            resolved_path,
            len(rows_to_seed),
            effective_batch_size,
        )
        return 0

    if not resolved_path.exists():
        logger.warning(
            "Database '%s' not found. A new database file will be initialized.",
            resolved_path,
        )
        if resolved_path.parent and str(resolved_path.parent) not in ("", "."):
            resolved_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        raw_conn = sqlite3.connect(
            str(resolved_path),
            timeout=10.0,
            isolation_level=None,
        )
        with closing(raw_conn) as conn:
            configure_sync_sqlite_connection(conn)
            cursor = conn.cursor()

            cursor.execute("BEGIN IMMEDIATE")
            try:
                logger.info(
                    "Step 1 & 2: Applying regional_cognates schema and indexes..."
                )
                _apply_schema_and_indexes(cursor)

                logger.info(
                    "Step 3: Seeding %d regional cognate row(s) in batches of %d...",
                    len(rows_to_seed),
                    effective_batch_size,
                )
                before_changes = conn.total_changes
                insert_sql = """
                    INSERT OR IGNORE INTO regional_cognates (
                        english_anchor,
                        kh_lemma,
                        th_lemma,
                        lo_lemma,
                        vi_lemma,
                        cognate_type,
                        confidence_score
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """
                for chunk in _iter_chunks(rows_to_seed, effective_batch_size):
                    cursor.executemany(insert_sql, chunk)

                cursor.execute("PRAGMA optimize")
                cursor.execute("COMMIT")
            except (sqlite3.Error, OSError, RuntimeError, ValueError, TypeError):
                try:
                    cursor.execute("ROLLBACK")
                except sqlite3.Error:
                    logger.warning(
                        "Rollback failed after error in '%s'.",
                        resolved_path,
                    )
                raise

            inserted_count = conn.total_changes - before_changes
            elapsed_ms = (time.perf_counter() - started_at) * 1000.0
            logger.info(
                "Migration completed on '%s' in %.1f ms (inserted %d new row(s)).",
                resolved_path,
                elapsed_ms,
                inserted_count,
            )
            return inserted_count
    except (
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        json.JSONDecodeError,
    ) as exc:
        logger.error("Migration failed, transaction rolled back: %s", exc)
        msg = f"Migration failed on '{resolved_path}': {exc}"
        raise MigrationError(msg) from exc


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Migrate and seed regional_cognates table."
    )
    parser.add_argument(
        "--db-path",
        default=DEFAULT_DB_PATH,
        help=f"Path to SQLite database (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--seed-json",
        default=None,
        help="Optional path to JSON file containing additional cognate records",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Batch size for executemany inserts (default: {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and normalize seed rows without modifying the database",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    try:
        run_migration(
            db_path=args.db_path,
            seed_json_path=args.seed_json,
            batch_size=args.batch_size,
            dry_run=args.dry_run,
        )
        return 0
    except MigrationError:
        return 1


if __name__ == "__main__":
    sys.exit(main())
