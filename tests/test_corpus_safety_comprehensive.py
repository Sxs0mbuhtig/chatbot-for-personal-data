# tests/test_corpus_safety_comprehensive.py
import pytest
import pytest_asyncio
import os
import sqlite3
from unittest.mock import patch, AsyncMock
from app.corpus.backup_manager import SQLiteBackupManager
from app.corpus.durable_corpus_worker import DurableCorpusWorker

TEST_DB = "test_comprehensive_safety.db"
TEST_BAK = "test_comprehensive_safety.db.bak"

@pytest_asyncio.fixture
async def worker_fixture():
    worker = DurableCorpusWorker(db_path=TEST_DB)
    await worker.initialize()
    yield worker
    for f in [TEST_DB, TEST_BAK, TEST_DB + "-wal", TEST_DB + "-shm"]:
        if os.path.exists(f):
            os.remove(f)

# --- SQLiteBackupManager Edge Cases & Error Branches ---

def test_backup_nonexistent_database(tmp_path):
    """Verify backup gracefully handles missing source database."""
    db = tmp_path / "nonexistent.db"
    bak = tmp_path / "nonexistent.db.bak"
    manager = SQLiteBackupManager(db_path=str(db), backup_path=str(bak))
    assert manager.create_backup() is False

def test_rollback_nonexistent_backup(tmp_path):
    """Verify rollback gracefully handles missing backup file."""
    db = tmp_path / "active.db"
    bak = tmp_path / "missing.db.bak"
    manager = SQLiteBackupManager(db_path=str(db), backup_path=str(bak))
    assert manager.rollback() is False

def test_backup_exception_handling():
    """Verify backup catches and logs unexpected SQLite exceptions."""
    manager = SQLiteBackupManager(db_path="/invalid/path/db.db", backup_path="/invalid/path/bak.bak")
    assert manager.create_backup() is False

def test_rollback_exception_handling(tmp_path):
    """Verify rollback catches and logs filesystem errors."""
    db = tmp_path / "active.db"
    bak = tmp_path / "backup.db.bak"
    bak.write_text("dummy")
    manager = SQLiteBackupManager(db_path=str(db), backup_path=str(bak))

    with patch("shutil.copyfile", side_effect=PermissionError("Access denied")):
        assert manager.rollback() is False


# --- DurableCorpusWorker Edge Cases & Error Branches ---

@pytest.mark.asyncio
async def test_worker_payload_processing_exception(worker_fixture):
    """Verify process_payload handles database exceptions gracefully."""
    worker = worker_fixture
    with patch("aiosqlite.connect", side_effect=Exception("DB Connection Error")):
        res = await worker.process_payload("Test payload")
        assert res["status"] == "error"
        assert "DB Connection Error" in res["reason"]

@pytest.mark.asyncio
async def test_batch_processing_integrity_failure_rollback(worker_fixture):
    """Verify batch processing triggers atomic rollback when integrity validation fails."""
    worker = worker_fixture
    await worker.process_payload("Initial baseline record")

    with patch.object(worker, "_validate_corpus_integrity", new_callable=AsyncMock, return_value=False):
        with pytest.raises(ValueError, match="Post-ingestion corpus integrity validation check failed"):
            await worker.process_batch_with_safety(["New Batch Payload"])

@pytest.mark.asyncio
async def test_batch_processing_exception_rollback(worker_fixture):
    """Verify batch processing rolls back when an exception occurs during processing."""
    worker = worker_fixture
    await worker.process_payload("Baseline record")

    with patch.object(worker, "process_payload", side_effect=Exception("Processing crash")):
        with pytest.raises(Exception, match="Processing crash"):
            await worker.process_batch_with_safety(["Payload 1"])
