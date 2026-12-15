import os

import pytest

from app.corpus.sanitizer import CorpusSanitizer
from app.corpus.storage import CorpusStagingStorage

TEST_DB = "test_corpus_staging.db"


@pytest.fixture(autouse=True)
async def setup_database():
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)
    storage = CorpusStagingStorage(db_path=TEST_DB)
    await storage.init_db()
    yield storage
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)


@pytest.mark.anyio
async def test_storage_upsert_and_deduplication(setup_database):
    storage = setup_database

    text = "កូនខ្មែរខំប្រឹងប្រែងសិក្សាស្រាវជ្រាវភាសាវិទ្យា."
    c_hash = CorpusSanitizer.compute_hash(text)

    # 1. Insert new article
    success, _msg = await storage.upsert_article(
        url="https://example.com/article-1",
        content_hash=c_hash,
        title="Test Article 1",
        sanitized_text=text,
        status="pending",
    )
    assert success is True

    # 2. Attempt duplicate content hash insertion (should be rejected)
    success_dup, msg_dup = await storage.upsert_article(
        url="https://example.com/article-duplicate",
        content_hash=c_hash,
        title="Duplicate Article",
        sanitized_text=text,
        status="pending",
    )
    assert success_dup is False
    assert "Duplicate content hash" in msg_dup

    # 3. Retrieve pending articles
    pending = await storage.get_articles_by_status(status="pending")
    assert len(pending) == 1
    assert pending[0]["title"] == "Test Article 1"

    # 4. Update status to indexed
    await storage.update_status(pending[0]["id"], status="indexed")
    indexed = await storage.get_articles_by_status(status="indexed")
    assert len(indexed) == 1
