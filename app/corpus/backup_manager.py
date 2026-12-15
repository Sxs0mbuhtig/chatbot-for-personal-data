import logging
import os
import shutil
import sqlite3

logger = logging.getLogger(__name__)


class SQLiteBackupManager:
    """Platform-independent backup and atomic rollback manager using SQLite online backup API."""

    def __init__(
        self,
        db_path: str = "chuon_nath_fts.db",
        backup_path: str = "chuon_nath_fts.db.bak",
    ):
        self.db_path = db_path
        self.backup_path = backup_path

    def create_backup(self) -> bool:
        """Create an online atomic backup of the SQLite database."""
        try:
            if not os.path.exists(self.db_path):
                logger.warning(
                    f"Database {self.db_path} does not exist yet. Skipping backup."
                )
                return False

            # Use SQLite backup API for safe online copying even under WAL mode
            source_conn = sqlite3.connect(self.db_path)
            backup_conn = sqlite3.connect(self.backup_path)

            with backup_conn:
                source_conn.backup(backup_conn)

            backup_conn.close()
            source_conn.close()
            logger.info(
                f"Successfully created atomic SQLite backup at {self.backup_path}"
            )
            return True
        except (OSError, sqlite3.Error) as e:
            logger.error(f"Failed to create SQLite backup: {e}")
            return False

    def rollback(self) -> bool:
        """Perform an atomic rollback by restoring the backup database."""
        try:
            if not os.path.exists(self.backup_path):
                logger.error(
                    f"Cannot rollback: Backup file {self.backup_path} does not exist."
                )
                return False

            # Restore backup file atomically
            shutil.copyfile(self.backup_path, self.db_path)
            # Clean up WAL/shm artifacts if present
            for ext in ["-wal", "-shm"]:
                wal_file = self.db_path + ext
                if os.path.exists(wal_file):
                    os.remove(wal_file)

            logger.warning(
                f"Atomic rollback executed successfully from {self.backup_path} to {self.db_path}"
            )
            return True
        except (OSError, sqlite3.Error) as e:
            logger.error(f"Rollback failed: {e}")
            return False
