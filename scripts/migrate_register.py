import asyncio
import aiosqlite
import os

DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")


async def run_migration():
    if not os.path.exists(DB_PATH):
        print(f"Error: Database file '{DB_PATH}' not found.")
        return

    print(f"Connecting to database: {DB_PATH}")
    async with aiosqlite.connect(DB_PATH) as db:
        # Inspect available tables in the database
        async with db.execute(
            "SELECT name FROM sqlite_master WHERE type='table';"
        ) as cursor:
            tables = [row[0] for row in await cursor.fetchall()]

        print(f"Found tables in database: {tables}")

        # Identify the correct lexicon/entry table candidate
        target_table = None
        for candidate in ["lexicon", "chuon_nath", "entries", "words", "dictionary"]:
            if candidate in tables:
                target_table = candidate
                break

        if not target_table and tables:
            target_table = tables[0]  # Fallback to the first available table

        if not target_table:
            print("Error: No tables found in the database.")
            return

        print(f"Target table identified as: '{target_table}'")

        # Check existing columns in the target table
        async with db.execute(f"PRAGMA table_info({target_table});") as cursor:
            columns = [row[1] for row in await cursor.fetchall()]

        if "register" in columns:
            print(
                f"Migration notice: Column 'register' already exists in the '{target_table}' table."
            )
            return

        print(
            f"Executing migration: Adding 'register' column and index to '{target_table}'..."
        )

        # Add register column with check constraints for sociolinguistic tiers
        await db.execute(f"""
            ALTER TABLE {target_table} ADD COLUMN register TEXT 
            CHECK(register IN ('royal', 'monk', 'formal', 'colloquial', 'obsolete'))
        """)

        # Create an index for high-performance register filtering
        await db.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{target_table}_register ON {target_table}(register);"
        )

        await db.commit()
        print(
            "Migration successful: Register classification columns and indexes created."
        )


if __name__ == "__main__":
    asyncio.run(run_migration())
