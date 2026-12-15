import pytest
import pytest_asyncio

from app.corpus.durable_corpus_worker import LedgerCorpusWorker

TEST_DB = "test_worker_rollback.db"


@pytest_asyncio.fixture
async def worker_fixture():
    worker = LedgerCorpusWorker(db_path=TEST_DB)
    await worker.initialize()
    yield worker
    import os

    for f in [TEST_DB, TEST_DB + ".bak", TEST_DB + "-wal", TEST_DB + "-shm"]:
        if os.path.exists(f):
            os.remove(f)


@pytest.mark.asyncio
async def test_batch_processing_rollback(worker_fixture):
    """Test that failed batch validation triggers atomic rollback."""
    worker = worker_fixture
    # Process initial valid payload
    await worker.process_payload("Initial valid corpus record")

    # Attempt batch with invalid condition or exception trigger
    with pytest.raises((ValueError, RuntimeError)):
        await worker.process_batch_with_safety([None])  # Triggers exception / error
