from scripts.migrate_regional_cognates import run_migration as _canon_run_migration
import asyncio
import aiosqlite
import os

DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")


def run_migration(*args, **kwargs):
    return _canon_run_migration(*args, **kwargs)


if __name__ == "__main__":
    asyncio.run(run_migration())
