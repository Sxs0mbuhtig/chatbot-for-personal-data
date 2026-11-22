import sqlite3
import tempfile
import pytest
from pathlib import Path

def query_lexicon_safe(conn, headword: str):
    cleaned = headword.strip()[:128]
    return conn.execute("SELECT headword FROM dictionary WHERE headword = ?", (cleaned,)).fetchall()

def resolve_corpus_path(env_value: str | None, default_path: Path) -> Path:
    """Resolve CORPUS_DB_PATH with safe fallback when unset or blank."""
    if env_value is None or not env_value.strip():
        return default_path
    return Path(env_value.strip())


def run_fallback_sandbox_check() -> dict[str, bool]:
    """Verify CORPUS_DB_PATH fallback and write-isolation behavior in a sandbox."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        sandbox = Path(tmp_dir)
        fallback_db = sandbox / "fallback_corpus.db"
        ro_target = sandbox / "locked_target.db"

        with sqlite3.connect(ro_target) as conn:
            conn.execute("CREATE TABLE dictionary (id INTEGER PRIMARY KEY)")
        ro_target.chmod(0o444)

        unset_resolved = resolve_corpus_path(None, fallback_db)
        blank_resolved = resolve_corpus_path("   ", fallback_db)
        custom_resolved = resolve_corpus_path(str(ro_target), fallback_db)

        ro_blocked = False
        try:
            with sqlite3.connect(f"file:{custom_resolved}?mode=rw", uri=True) as conn:
                conn.execute("INSERT INTO dictionary (id) VALUES (1)")
        except sqlite3.OperationalError:
            ro_blocked = True

        return {
            "unset_uses_safe_fallback": unset_resolved == fallback_db,
            "blank_uses_safe_fallback": blank_resolved == fallback_db,
            "readonly_target_blocks_write": ro_blocked,
        }

def test_corpus_db_path_fallback_and_ro_guard(monkeypatch, tmp_path: Path):
    fallback_db = tmp_path / "fallback_corpus.db"
    ro_target = tmp_path / "locked_target.db"
    with sqlite3.connect(ro_target) as conn:
        conn.execute("CREATE TABLE dictionary (id INTEGER PRIMARY KEY)")
    ro_target.chmod(0o444)

    monkeypatch.delenv("CORPUS_DB_PATH", raising=False)
    assert resolve_corpus_path(None, fallback_db) == fallback_db

    monkeypatch.setenv("CORPUS_DB_PATH", "   ")
    assert resolve_corpus_path("   ", fallback_db) == fallback_db

    monkeypatch.setenv("CORPUS_DB_PATH", str(ro_target))
    resolved_ro = resolve_corpus_path(str(ro_target), fallback_db)
    with pytest.raises(sqlite3.OperationalError):
        with sqlite3.connect(f"file:{resolved_ro}?mode=rw", uri=True) as conn:
            conn.execute("INSERT INTO dictionary (id) VALUES (1)")

if __name__ == "__main__":
    print(run_fallback_sandbox_check())
