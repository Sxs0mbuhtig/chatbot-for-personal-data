import hashlib

import aiosqlite


class IngestionLedger:
    """Cryptographic content-hashing (SHA-256) idempotency ledger for staging & FSM ingestion."""

    def __init__(self, db_path: str = "chuon_nath_fts.db"):
        self.db_path = db_path

    async def init_ledger(self):
        """Ensure the deduplication ledger table exists."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS staging_ledger (
                    content_hash TEXT PRIMARY KEY,
                    source_url TEXT,
                    status TEXT DEFAULT 'processed',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.commit()

    @staticmethod
    def compute_hash(payload: str) -> str:
        """Compute SHA-256 cryptographic hash of incoming payload."""
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    async def check_and_register(
        self, content_hash: str, source_url: str | None = None
    ) -> tuple[bool, str]:
        """Check if content hash already exists. If new, register it.

        Returns:
            (is_duplicate: bool, message: str)
        """
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT content_hash, status FROM staging_ledger WHERE content_hash = ?",
                (content_hash,),
            ) as cursor:
                row = await cursor.fetchone()
                if row:
                    return (
                        True,
                        f"Duplicate payload detected for hash {content_hash} (Status: {row[1]})",
                    )

            try:
                await db.execute(
                    "INSERT INTO staging_ledger (content_hash, source_url, status) VALUES (?, ?, 'processing')",
                    (content_hash, source_url),
                )
                await db.commit()
                return False, "New payload registered successfully"
            except (OSError, RuntimeError, ValueError) as e:
                return True, f"Ledger conflict / duplicate: {e}"
