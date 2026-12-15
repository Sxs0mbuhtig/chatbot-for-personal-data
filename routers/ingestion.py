import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

# Correctly locate root directory and load .env configuration
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

# Ensure a safe test fallback if TYPESENSE_API_KEY is not set in environment during test collection
if not os.getenv("TYPESENSE_API_KEY") and os.getenv("PYTEST_CURRENT_TEST"):
    os.environ["TYPESENSE_API_KEY"] = "test-typesense-api-key"

router = APIRouter(prefix="/api/v1/corpus", tags=["Corpus Ingestion"])


class PayloadRequest(BaseModel):
    payload: str
    source_url: str | None = None


@router.post("/ingest")
async def ingest_corpus_payload(request: Request, body: PayloadRequest):
    """Endpoint to ingest new corpus payloads through the idempotent LedgerCorpusWorker."""
    worker = getattr(request.app.state, "corpus_worker", None)
    if not worker:
        raise HTTPException(
            status_code=500, detail="LedgerCorpusWorker not initialized in app state."
        )

    result = await worker.process_payload(body.payload, source_url=body.source_url)
    return result
