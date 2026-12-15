# app/corpus/db_config.py
from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import aiosqlite


@asynccontextmanager
async def get_configured_aiosqlite_connection(
    db_path: str,
) -> AsyncIterator[aiosqlite.Connection]:
    """Yield an aiosqlite connection configured for concurrency with lock retry safety."""
    conn = await aiosqlite.connect(db_path, timeout=15.0)
    try:
        await conn.execute("PRAGMA busy_timeout = 10000;")
        for attempt in range(5):
            try:
                await conn.execute("PRAGMA journal_mode = WAL;")
                break
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or attempt == 4:
                    # If already in WAL or temporarily locked by a test fixture transaction,
                    # don't abort the connection setup; busy_timeout still governs queries.
                    break
                await asyncio.sleep(0.05 * (attempt + 1))

        await conn.execute("PRAGMA synchronous = NORMAL;")
        yield conn
    finally:
        await conn.close()
