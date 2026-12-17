#!/usr/bin/env python3
"""Diagnostic script for variant fan-out, corpus existence of expected strings, and envelope keys."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def ts_search(
    q: str, collection: str, host: str, port: str, api_key: str, per_page: int = 5
) -> dict[str, Any]:
    import httpx

    url = f"http://{host}:{port}/collections/{collection}/documents/search"
    headers = {"X-TYPESENSE-API-KEY": api_key} if api_key else {}
    params = {
        "q": q,
        "query_by": "canonical_headword,headword,norm_headword,definition,variants",
        "per_page": per_page,
    }
    t0 = time.perf_counter()
    r = httpx.get(url, params=params, headers=headers, timeout=5.0)
    ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if r.status_code != 200:
        return {"status": r.status_code, "ms": ms, "error": r.text[:200]}
    body = r.json()
    sample = []
    for h in body.get("hits", [])[:3]:
        doc = h.get("document") or {}
        sample.append(
            {
                "id": doc.get("id"),
                "headword": doc.get("headword"),
                "canonical_headword": doc.get("canonical_headword"),
                "norm_headword": doc.get("norm_headword"),
            }
        )
    return {"status": 200, "ms": ms, "found": body.get("found"), "top3": sample}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Diagnose fan-out count, corpus presence, and API envelope."
    )
    parser.add_argument(
        "--collection", default=os.getenv("TYPESENSE_COLLECTION", "omnisense_lexicon")
    )
    parser.add_argument(
        "--quiet-httpx", action="store_true", help="Silence per-request httpx INFO logs"
    )
    args = parser.parse_args()

    if args.quiet_httpx:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpx2").setLevel(logging.WARNING)

    for k, v in (
        ("RATE_LIMIT_SANDBOX_BURST", "1000"),
        ("RATE_LIMIT_SANDBOX_SUSTAINED", "5000"),
        ("RATE_LIMIT_DEVELOPER_BURST", "1000"),
        ("RATE_LIMIT_DEVELOPER_SUSTAINED", "5000"),
    ):
        os.environ.setdefault(k, v)
    os.environ["TYPESENSE_COLLECTION"] = args.collection

    ts_host = os.getenv("TYPESENSE_HOST", "localhost")
    ts_port = os.getenv("TYPESENSE_PORT", "8108")
    ts_key = os.getenv("TYPESENSE_API_KEY", "")

    print("=== 1. Direct Typesense Existence Check for Expected Strings ===")
    for probe in ("តម្រួត", "តំរួត", "ខ្មែរសិក្សា", "ខ្មែរ\u200bសិក្សា", "សិក្សា"):
        print(
            f"  probe={probe!r} -> {ts_search(probe, args.collection, ts_host, ts_port, ts_key)}"
        )

    import httpx as _httpx
    from fastapi.testclient import TestClient

    from main import app

    print("\n=== 2. API Call Fan-Out & Envelope Inspection ===")
    test_queries = [
        ("តំរួត", "km", "តម្រួត"),
        ("ខ្មែរ\u200bសិក្សា", "km", "ខ្មែរ\u200bសិក្សា"),
        ("ខ្មែរ\u200bសិក្សា", "km", "ខ្មែរសិក្សា"),
        ("Computer Linguistics", "en", "Computer Linguistics"),
        ("คอมพิวเตอร์", "th", "คอมพิวเตอร์"),
    ]

    orig_get = _httpx.get
    with TestClient(app) as client:
        for q, lang, expected in test_queries:
            ts_calls = 0

            def counted_get(*a: Any, **kw: Any) -> Any:
                nonlocal ts_calls
                ts_calls += 1
                return orig_get(*a, **kw)

            _httpx.get = counted_get
            try:
                t0 = time.perf_counter()
                resp = client.get(
                    "/api/v1/dictionary/search",
                    params={"q": q, "lang": lang, "limit": 5},
                )
                total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            finally:
                _httpx.get = orig_get

            body = resp.json() if resp.status_code == 200 else {}
            results = body.get("results") or []
            print(
                f"  q={q!r} lang={lang} expected={expected!r} | "
                f"status={resp.status_code} ms={total_ms} ts_calls={ts_calls} "
                f"results={len(results)} keys={list(body.keys())}"
            )
            if not results:
                non_result_meta = {k: v for k, v in body.items() if k != "results"}
                print(
                    f"    empty-results envelope: {json.dumps(non_result_meta, ensure_ascii=False)}"
                )


if __name__ == "__main__":
    main()
