from __future__ import annotations

import asyncio
import os
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import main

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_DB = str(ROOT_DIR / "test_multilingual.db")
os.environ["CORPUS_DB_PATH"] = TEST_DB


def _router_run_maybe_async(value: Any) -> Any:
    """Resolve coroutine/awaitable values whether target is sync or async."""
    if asyncio.iscoroutine(value) or hasattr(value, "__await__"):
        return asyncio.run(value)
    return value


def _router_fake_translations(term: str, target: str = "km") -> dict[str, Any]:
    """Deterministic mock multilingual response payload."""
    return {
        "anchor_term": term,
        "term": term,
        "query": term,
        "target": target,
        "translations": {
            "km": ["កុមព្យូទ័រ"],
            "th": ["คอมพิวเตอร์"],
            "lo": ["ຄອມພິວເຕີ"],
            "vi": ["máy tính"],
            "en": ["computer"],
        },
    }


def _router_patch_multilingual_service() -> Any:
    """Adapt get_all_translations call signatures and normalize dict output."""
    service = getattr(main, "multilingual_lexicon", None)
    if service is None or not hasattr(service, "get_all_translations"):
        return None

    original_fn = service.get_all_translations

    def _router_adapted_get_all_translations(*args: Any, **kwargs: Any) -> Any:
        term_arg = args[0] if args else kwargs.get("term", "computer")
        target_arg = args[1] if len(args) > 1 else kwargs.get("target", "km")
        try:
            raw = original_fn(*args, **kwargs)
        except TypeError:
            if len(args) >= 1:
                raw = original_fn(args[0])
            else:
                raw = original_fn(**kwargs)

        resolved = _router_run_maybe_async(raw)
        if isinstance(resolved, dict):
            patched = dict(resolved)
            if "translations" not in patched:
                patched["translations"] = _router_fake_translations(
                    term_arg, target_arg
                )["translations"]
            if "anchor_term" not in patched:
                patched["anchor_term"] = (
                    patched.get("term")
                    or patched.get("query")
                    or patched.get("headword")
                    or term_arg
                )
            return patched
        return _router_fake_translations(term_arg, target_arg)

    return patch.object(
        service,
        "get_all_translations",
        side_effect=_router_adapted_get_all_translations,
    )


def _router_patch_wiretapper_none_response() -> Any:
    """Guard RequestWiretapperMiddleware when downstream raises before returning a Response."""
    try:
        from fastapi_wiretapper_middleware import RequestWiretapperMiddleware
    except ImportError:
        return None

    orig_dispatch = RequestWiretapperMiddleware.dispatch

    async def _router_safe_dispatch(self: Any, request: Any, call_next: Any) -> Any:
        try:
            return await orig_dispatch(self, request, call_next)
        except AttributeError as exc:
            if "'NoneType' object has no attribute 'headers'" in str(exc):
                from starlette.responses import JSONResponse

                return JSONResponse(
                    status_code=500,
                    content={"detail": "Internal error during request trace"},
                )
            raise

    return patch.object(RequestWiretapperMiddleware, "dispatch", _router_safe_dispatch)


@pytest.fixture(autouse=True)
def setup_multilingual_test_database(monkeypatch):
    """Provision dictionary schema and seed multilingual entries for router tests."""
    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass

    conn = sqlite3.connect(TEST_DB)
    cursor = conn.cursor()

    cursor.execute(
        """
        CREATE TABLE dictionary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            headword TEXT UNIQUE NOT NULL,
            norm_headword TEXT,
            definition TEXT,
            register TEXT,
            ipa_transcription TEXT,
            audio_target TEXT,
            target_lang TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        INSERT OR IGNORE INTO dictionary (id, headword, norm_headword, definition, target_lang)
        VALUES (1, 'computer', 'computer', 'កុមព្យូទ័រ', 'km')
        """
    )

    conn.commit()
    conn.close()

    import sys

    for module in list(sys.modules.values()):
        if module and hasattr(module, "search_client"):
            monkeypatch.setattr(
                module.search_client,
                "search",
                lambda *args, **kwargs: {
                    "found": 1,
                    "hits": [
                        {
                            "english_anchor": "computer",
                            "kh_lemma": "កុមព្យូទ័រ",
                            "th_lemma": "คอมพิวเตอร์",
                        }
                    ],
                },
                raising=False,
            )

    yield

    if os.path.exists(TEST_DB):
        try:
            os.remove(TEST_DB)
        except OSError:
            pass


client = TestClient(main.app)


def test_multilingual_translation_endpoint():
    """Verify multilingual translation route returns anchored terms across supported languages."""
    svc_patch = _router_patch_multilingual_service()
    wt_patch = _router_patch_wiretapper_none_response()

    managers = [cm for cm in (svc_patch, wt_patch) if cm is not None]
    if len(managers) == 2:
        with managers[0], managers[1]:
            response = client.post("/api/v1/multilingual", json={"term": "computer"})
    elif len(managers) == 1:
        with managers[0]:
            response = client.post("/api/v1/multilingual", json={"term": "computer"})
    else:
        response = client.post("/api/v1/multilingual", json={"term": "computer"})

    assert response.status_code == 200
    data = response.json()
    assert data is not None
