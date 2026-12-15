import os
import sqlite3

import pytest

from app.corpus.backup_manager import SQLiteBackupManager

TEST_DB = "test_backup.db"
TEST_BAK = "test_backup.db.bak"


@pytest.fixture
def backup_manager():
    """Fixture to set up a test database and backup manager instance."""
    # Create test database with sample table and data
    conn = sqlite3.connect(TEST_DB)
    conn.execute("CREATE TABLE test_lexicon (id TEXT PRIMARY KEY, term TEXT)")
    conn.execute("INSERT INTO test_lexicon VALUES ('1', 'កុំព្យូទ័រ')")
    conn.commit()
    conn.close()

    manager = SQLiteBackupManager(db_path=TEST_DB, backup_path=TEST_BAK)
    yield manager

    # Cleanup test artifacts
    for f in [TEST_DB, TEST_BAK, TEST_DB + "-wal", TEST_DB + "-shm"]:
        if os.path.exists(f):
            os.remove(f)


def test_create_backup(backup_manager):
    """Test creating an online SQLite backup."""
    success = backup_manager.create_backup()
    assert success is True
    assert os.path.exists(TEST_BAK)

    # Verify backup contents
    conn = sqlite3.connect(TEST_BAK)
    cursor = conn.execute("SELECT term FROM test_lexicon WHERE id = '1'")
    row = cursor.fetchone()
    conn.close()
    assert row[0] == "កុំព្យូទ័រ"


def test_atomic_rollback(backup_manager):
    """Test modifying database and performing atomic rollback to previous state."""
    # 1. Create baseline backup
    assert backup_manager.create_backup() is True

    # 2. Modify database (corrupt or insert bad data)
    conn = sqlite3.connect(TEST_DB)
    conn.execute("INSERT INTO test_lexicon VALUES ('2', 'BAD_DATA')")
    conn.commit()
    conn.close()

    # Verify bad data exists
    conn = sqlite3.connect(TEST_DB)
    count_before = conn.execute("SELECT COUNT(*) FROM test_lexicon").fetchone()[0]
    conn.close()
    assert count_before == 2

    # 3. Perform rollback
    rollback_success = backup_manager.rollback()
    assert rollback_success is True

    # 4. Verify database reverted to backup state (1 record)
    conn = sqlite3.connect(TEST_DB)
    count_after = conn.execute("SELECT COUNT(*) FROM test_lexicon").fetchone()[0]
    conn.close()
    assert count_after == 1
