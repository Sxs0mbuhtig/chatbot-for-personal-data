import os

import pytest
import pytest_asyncio

from app.corpus.idempotency import IngestionLedger

TEST_DB = "test_idempotency.db"


@pytest_asyncio.fixture
async def setup_and_teardown_db():
    """Fixture to initialize and clean up the test SQLite database."""
    ledger = IngestionLedger(db_path=TEST_DB)
    await ledger.init_ledger()
    yield ledger
    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)


@pytest.mark.asyncio
async def test_sha256_content_hashing():
    """Verify SHA-256 hashing is deterministic and produces expected hex length."""
    payload = "Test Khmer Lexicon Staging Payload"
    h1 = IngestionLedger.compute_hash(payload)
    h2 = IngestionLedger.compute_hash(payload)

    assert len(h1) == 64
    assert h1 == h2
    assert h1 != IngestionLedger.compute_hash("Different Payload")


@pytest.mark.asyncio
async def test_ledger_registration_and_duplication(setup_and_teardown_db):
    """Test registering a new payload and catching duplicate payloads."""
    ledger = setup_and_teardown_db
    payload = "Sample Article Content for Staging"
    content_hash = ledger.compute_hash(payload)
    url = "https://example.com/article-1"

    # First attempt: Should register successfully as new
    is_dup_1, msg_1 = await ledger.check_and_register(content_hash, source_url=url)
    assert is_dup_1 is False
    assert "registered successfully" in msg_1

    # Second attempt with same hash: Should be detected as a duplicate
    is_dup_2, msg_2 = await ledger.check_and_register(content_hash, source_url=url)
    assert is_dup_2 is True
    assert "Duplicate payload detected" in msg_2
