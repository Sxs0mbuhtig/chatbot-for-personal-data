import pytest
from app.corpus.backup_manager import SQLiteBackupManager

def test_backup_manager_edge_nonexistent_database(tmp_path):
    """Test creating a backup when the source database doesn't exist."""
    db = tmp_path / "missing.db"
    bak = tmp_path / "missing.db.bak"
    manager = SQLiteBackupManager(db_path=str(db), backup_path=str(bak))
    assert manager.create_backup() is False

def test_backup_manager_edge_rollback_nonexistent_backup(tmp_path):
    """Test rolling back when the backup file does not exist."""
    db = tmp_path / "active.db"
    bak = tmp_path / "nonexistent.db.bak"
    manager = SQLiteBackupManager(db_path=str(db), backup_path=str(bak))
    assert manager.rollback() is False
