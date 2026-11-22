import sqlite3
import aiosqlite
import logging
from contextlib import asynccontextmanager

logger = logging.getLogger("km_lexicon.db")

@asynccontextmanager
async def get_configured_aiosqlite_connection(db_path: str = "chuon_nath_fts.db"):
    """Context manager that yields an aiosqlite connection with WAL mode
    and tuned busy timeout enabled, preventing duplicate thread startup.
    """
    async with aiosqlite.connect(db_path) as db:
        await db.execute("PRAGMA journal_mode=WAL;")
        await db.execute("PRAGMA busy_timeout=5000;")
        await db.execute("PRAGMA synchronous=NORMAL;")  # Recommended durability/performance balance for WAL
        yield db

def configure_sync_sqlite_connection(conn: sqlite3.Connection):
    """Configures a standard synchronous sqlite3 connection."""
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
