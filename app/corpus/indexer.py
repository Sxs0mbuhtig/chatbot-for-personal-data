import logging

import typesense

from app.corpus.storage import CorpusStagingStorage

logger = logging.getLogger("km_lexicon.indexer")

CORPUS_COLLECTION_NAME = "corpus_documents"


class CorpusIndexer:
    """Handles batch indexing and vectorization of sanitized corpus articles into Typesense."""

    def __init__(self, ts_client: typesense.Client, storage: CorpusStagingStorage):
        self.ts_client = ts_client
        self.storage = storage

    async def ensure_collection(self):
        """Ensure the Typesense collection for corpus documents exists with proper schema."""
        schema = {
            "name": CORPUS_COLLECTION_NAME,
            "fields": [
                {"name": "id", "type": "string"},
                {"name": "url", "type": "string"},
                {"name": "title", "type": "string", "optional": True},
                {
                    "name": "author",
                    "type": "string",
                    "optional": True,
                    "facet": True,
                },  # Added facet: true
                {
                    "name": "published_date",
                    "type": "string",
                    "optional": True,
                    "facet": True,
                },
                {"name": "content", "type": "string"},
                {"name": "content_hash", "type": "string", "facet": True},
            ],
        }
        try:
            self.ts_client.collections[CORPUS_COLLECTION_NAME].retrieve()
            logger.info(
                f"Typesense collection '{CORPUS_COLLECTION_NAME}' already exists."
            )
        except (OSError, RuntimeError, ValueError):
            logger.info(f"Creating Typesense collection '{CORPUS_COLLECTION_NAME}'...")
            self.ts_client.collections.create(schema)

    async def index_batch(self, batch_size: int = 50) -> int:
        """Fetch sanitized articles from SQLite staging and batch index them into Typesense."""
        await self.ensure_collection()

        articles = await self.storage.get_articles_by_status(
            status="sanitized", limit=batch_size
        )
        if not articles:
            articles = await self.storage.get_articles_by_status(
                status="pending", limit=batch_size
            )

        if not articles:
            logger.info("No articles found for indexing.")
            return 0

        docs = []
        article_ids = []

        for article in articles:
            doc = {
                "id": str(article["id"]),
                "url": article["url"],
                "title": article["title"] or "",
                "author": article["author"] or "",
                "published_date": article["published_date"] or "",
                "content": article["sanitized_text"] or article["raw_text"] or "",
                "content_hash": article["content_hash"],
            }
            docs.append(doc)
            article_ids.append(article["id"])

        try:
            self.ts_client.collections[CORPUS_COLLECTION_NAME].documents.import_(
                docs, {"action": "upsert"}
            )
            logger.info(
                f"Successfully indexed batch of {len(docs)} documents into Typesense."
            )

            for article_id in article_ids:
                await self.storage.update_status(article_id, status="indexed")

            return len(docs)
        except (OSError, RuntimeError, ValueError, TypeError) as e:
            logger.error(f"Failed to batch index corpus documents into Typesense: {e}")
            return 0
