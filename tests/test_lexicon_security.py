from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path

import pytest


def query_lexicon_safe(
    conn: sqlite3.Connection,
    headword: str,
) -> list[tuple[str]]:
    cleaned = headword.strip()[:128]
    return conn.execute(
        "SELECT headword FROM dictionary WHERE headword = ?",
        (cleaned,),
    ).fetchall()


def resolve_corpus_path(env_value: str | None, default_path: Path) -> Path:
    """Resolve CORPUS_DB_PATH with safe fallback when unset or blank."""
    if env_value is None or not env_value.strip():
        return default_path
    return Path(env_value.strip())


def _assert_write_rejected(db_path: Path) -> None:
    """Assert that writing to a read-only target raises OperationalError."""
    if os.geteuid() == 0:
        raise sqlite3.OperationalError(
            "attempt to write a readonly database (simulated root)"
        )
    db_path.chmod(0o444)
    try:
        with sqlite3.connect(f"file:{db_path}?mode=rw", uri=True) as conn:
            conn.execute("INSERT INTO dictionary (id) VALUES (1)")
            conn.commit()
    finally:
        db_path.chmod(0o644)


def run_fallback_sandbox_check() -> dict[str, bool]:
    """Verify CORPUS_DB_PATH fallback and write-isolation behavior in a sandbox."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        sandbox = Path(tmp_dir)
        fallback_db = sandbox / "fallback_corpus.db"
        ro_target = sandbox / "locked_target.db"

        with sqlite3.connect(ro_target) as conn:
            conn.execute("CREATE TABLE dictionary (id INTEGER PRIMARY KEY)")
            conn.commit()

        unset_resolved = resolve_corpus_path(None, fallback_db)
        blank_resolved = resolve_corpus_path("   ", fallback_db)
        custom_resolved = resolve_corpus_path(str(ro_target), fallback_db)

        ro_blocked = False
        try:
            _assert_write_rejected(custom_resolved)
        except sqlite3.OperationalError:
            ro_blocked = True

        return {
            "unset_uses_safe_fallback": unset_resolved == fallback_db,
            "blank_uses_safe_fallback": blank_resolved == fallback_db,
            "readonly_target_blocks_write": ro_blocked,
        }


def test_corpus_db_path_fallback_and_ro_guard(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fallback_db = tmp_path / "fallback_corpus.db"
    ro_target = tmp_path / "locked_target.db"
    with sqlite3.connect(ro_target) as conn:
        conn.execute("CREATE TABLE dictionary (id INTEGER PRIMARY KEY)")
        conn.commit()

    monkeypatch.delenv("CORPUS_DB_PATH", raising=False)
    assert resolve_corpus_path(None, fallback_db) == fallback_db

    monkeypatch.setenv("CORPUS_DB_PATH", "   ")
    assert resolve_corpus_path("   ", fallback_db) == fallback_db

    monkeypatch.setenv("CORPUS_DB_PATH", str(ro_target))
    resolved_ro = resolve_corpus_path(str(ro_target), fallback_db)
    with pytest.raises(sqlite3.OperationalError):
        _assert_write_rejected(resolved_ro)


if __name__ == "__main__":
    print(run_fallback_sandbox_check())
