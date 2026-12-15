import logging
from typing import Any

import aiosqlite

logger = logging.getLogger("km_lexicon.storage")


class CorpusStagingStorage:
    """Manages SQLite staging table and persistence for crawled and sanitized corpus articles."""

    def __init__(self, db_path: str = "km_lexicon.db"):
        self.db_path = db_path

    async def init_db(self):
        """Initialize the corpus_staging table with indexes for fast lookup and deduplication."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS corpus_staging (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    title TEXT,
                    author TEXT,
                    published_date TEXT,
                    content_hash TEXT UNIQUE NOT NULL,
                    raw_text TEXT,
                    sanitized_text TEXT,
                    status TEXT DEFAULT 'pending',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_corpus_hash ON corpus_staging (content_hash);"
            )
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_corpus_status ON corpus_staging (status);"
            )
            await db.commit()
            logger.info("Corpus staging database initialized successfully.")

    async def upsert_article(
        self,
        url: str,
        content_hash: str,
        title: str | None = None,
        author: str | None = None,
        published_date: str | None = None,
        raw_text: str | None = None,
        sanitized_text: str | None = None,
        status: str = "pending",
    ) -> tuple[bool, str]:
        """Insert or update a corpus article, respecting URL and content_hash uniqueness.
        Returns (success: bool, message: str).
        """
        async with aiosqlite.connect(self.db_path) as db:
            try:
                # Check if content hash already exists (exact duplicate content)
                cursor = await db.execute(
                    "SELECT id, url FROM corpus_staging WHERE content_hash = ?",
                    (content_hash,),
                )
                existing_hash = await cursor.fetchone()
                if existing_hash:
                    return (
                        False,
                        f"Duplicate content hash matches existing record ID {existing_hash[0]} (URL: {existing_hash[1]})",
                    )

                await db.execute(
                    """
                    INSERT INTO corpus_staging (
                        url, title, author, published_date, content_hash, raw_text, sanitized_text, status, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(url) DO UPDATE SET
                        title = excluded.title,
                        author = excluded.author,
                        published_date = excluded.published_date,
                        content_hash = excluded.content_hash,
                        raw_text = excluded.raw_text,
                        sanitized_text = excluded.sanitized_text,
                        status = excluded.status,
                        updated_at = CURRENT_TIMESTAMP
                    """,
                    (
                        url,
                        title,
                        author,
                        published_date,
                        content_hash,
                        raw_text,
                        sanitized_text,
                        status,
                    ),
                )
                await db.commit()
                return True, "Article successfully staged."
            except (OSError, RuntimeError, ValueError) as e:
                logger.error(f"Error persisting article {url}: {e}")
                return False, str(e)

    async def get_articles_by_status(
        self, status: str = "pending", limit: int = 50
    ) -> list[dict[str, Any]]:
        """Retrieve staged articles filtered by processing status."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                "SELECT * FROM corpus_staging WHERE status = ? LIMIT ?", (status, limit)
            )
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]

    async def update_status(self, article_id: int, status: str):
        """Update the processing status of a staged corpus article."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE corpus_staging SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (status, article_id),
            )
            await db.commit()
