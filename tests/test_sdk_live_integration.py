from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import subprocess

import httpx
import pytest

from sdks.python.km_lexicon_sdk import AsyncKmLexiconClient, KmLexiconClient

API_BASE_URL = os.getenv("KM_LEXICON_API_URL", "http://127.0.0.1:8000")
TYPESENSE_URL = os.getenv("TYPESENSE_URL", "http://localhost:8108")
TYPESENSE_API_KEY = os.getenv("TYPESENSE_API_KEY", "xyz_secret_key_123")


def _live_stack_available() -> bool:
    try:
        health_resp = httpx.get(f"{API_BASE_URL}/health", timeout=1.5)
        ts_resp = httpx.get(
            f"{TYPESENSE_URL}/collections/omnisense_lexicon",
            headers={"X-TYPESENSE-API-KEY": TYPESENSE_API_KEY},
            timeout=1.5,
        )
        search_probe = httpx.get(
            f"{API_BASE_URL}/api/v1/dictionary/search",
            params={"q": "a", "per_page": 1},
            timeout=2.0,
        )
        return (
            health_resp.status_code == 200
            and ts_resp.status_code == 200
            and search_probe.status_code < 500
        )
    except (httpx.HTTPError, OSError, RuntimeError, ValueError):
        return False


def _sha256_file(path: str) -> str | None:
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


pytestmark = pytest.mark.skipif(
    not _live_stack_available(),
    reason="Healthy live FastAPI (127.0.0.1:8000 /api/v1/dictionary/search) and Typesense (omnisense_lexicon) required",
)


def test_live_python_and_js_sdks_preserve_chuon_nath_fts() -> None:
    before_hash = _sha256_file("chuon_nath_fts.db")

    with KmLexiconClient(API_BASE_URL) as sync_client:
        env = sync_client.search("កម្ពុជា", per_page=3)
        assert env.status_code == 200
        assert env.outcome in {"permitted", "degraded"}
        assert isinstance(env.data, dict)

    async def _check_async() -> None:
        async with AsyncKmLexiconClient(API_BASE_URL) as async_client:
            a_env = await async_client.search("computer", per_page=2)
            assert a_env.status_code == 200
            assert a_env.outcome in {"permitted", "degraded"}

    asyncio.run(_check_async())

    if shutil.which("node"):
        script = (
            'import { KmLexiconClient } from "./sdks/js/src/index.mjs";\n'
            f'const c = new KmLexiconClient({{ baseUrl: {API_BASE_URL!r} }});\n'
            'const r = await c.search("computer", { per_page: 2 });\n'
            'if (r.statusCode !== 200 || !["permitted", "degraded"].includes(r.outcome)) {\n'
            '  throw new Error("Unexpected JS SDK response: " + JSON.stringify(r));\n'
            '}\n'
        )
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"JS SDK live check failed: {proc.stderr}"

    after_hash = _sha256_file("chuon_nath_fts.db")
    assert before_hash == after_hash
