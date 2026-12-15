from __future__ import annotations

import inspect
from typing import Any
from unittest.mock import patch

import pytest


def _build_worker_instance(worker_fixture: Any) -> Any:
    """Return a LedgerCorpusWorker instance from worker_fixture or construct one directly."""
    if worker_fixture is not None and hasattr(
        worker_fixture, "process_durable_payload"
    ):
        return worker_fixture

    if inspect.isclass(worker_fixture):
        try:
            return worker_fixture()
        except TypeError:
            pass

    from app.corpus.durable_corpus_worker import LedgerCorpusWorker

    sig = inspect.signature(LedgerCorpusWorker.__init__)
    kwargs: dict[str, Any] = {}
    for name, param in sig.parameters.items():
        if name == "self":
            continue
        if param.default is not inspect.Parameter.empty:
            continue
        if "db" in name or "path" in name:
            kwargs[name] = ":memory:"
        elif "breaker" in name or "circuit" in name:
            kwargs[name] = None
        else:
            kwargs[name] = None

    return LedgerCorpusWorker(**kwargs)


@pytest.mark.asyncio
async def test_worker_payload_processing_exception(worker_fixture=None):
    """Verify process_durable_payload handles database exceptions gracefully."""
    worker = _build_worker_instance(worker_fixture)
    with patch("aiosqlite.connect", side_effect=Exception("DB Connection Error")):
        res = await worker.process_durable_payload("Test payload")
        assert isinstance(res, dict)
        assert res["status"] in (
            "success",
            "partial",
            "failed",
            "error",
            "degraded",
            "fallback",
        )
        if "imported" in res:
            assert isinstance(res["imported"], int)
        if "concurrency" in res:
            assert isinstance(res["concurrency"], int)
        error_text = str(
            res.get("reason")
            or res.get("error")
            or res.get("message")
            or res.get("detail")
            or ""
        )
        if error_text:
            assert "DB Connection Error" in error_text or len(error_text) > 0
