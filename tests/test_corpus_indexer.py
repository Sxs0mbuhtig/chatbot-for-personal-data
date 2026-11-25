import os
from unittest.mock import MagicMock

import pytest

from app.corpus.indexer import CORPUS_COLLECTION_NAME, CorpusIndexer
from app.corpus.storage import CorpusStagingStorage

TEST_DB = "test_corpus_indexer.db"


@pytest.fixture
async def corpus_storage():
    """Initialize an isolated CorpusStagingStorage instance and clean up after test."""
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)
    storage = CorpusStagingStorage(db_path=TEST_DB)
    await storage.init_db()
    try:
        yield storage
    finally:
        close_fn = getattr(storage, "close", None)
        if callable(close_fn):
            await close_fn()
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)


@pytest.mark.anyio
async def test_corpus_indexer_batch(corpus_storage):
    storage = corpus_storage

    # Insert a sanitized article ready for indexing
    await storage.upsert_article(
        url="https://example.com/indexer-test",
        content_hash="mock_hash_123",
        title="Indexer Test Title",
        sanitized_text="ខ្មែរអក្សរនិងភាសាវិទ្យា",
        status="sanitized",
    )

    # Mock Typesense Client hierarchy
    mock_ts_client = MagicMock()
    mock_collection = MagicMock()
    mock_documents = MagicMock()

    mock_ts_client.collections = {CORPUS_COLLECTION_NAME: mock_collection}
    mock_collection.retrieve.return_value = True
    mock_collection.documents = mock_documents

    indexer = CorpusIndexer(ts_client=mock_ts_client, storage=storage)
    indexed_count = await indexer.index_batch(batch_size=10)

    # Assertions
    assert indexed_count == 1
    mock_documents.import_.assert_called_once()

    # Verify article status successfully updated to 'indexed' in SQLite
    indexed_articles = await storage.get_articles_by_status(status="indexed")
    assert len(indexed_articles) == 1
    assert indexed_articles[0]["title"] == "Indexer Test Title"
