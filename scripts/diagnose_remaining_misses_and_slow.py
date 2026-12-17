#!/usr/bin/env python3
"""Targeted diagnostic for the 2 API misses, TS top-10 misses, and ~149ms slow cases."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def inspect_typesense_top(
    query: str, collection: str, host: str, port: str, api_key: str
) -> dict[str, Any]:
    import httpx

    url = f"http://{host}:{port}/collections/{collection}/documents/search"
    headers = {"X-TYPESENSE-API-KEY": api_key} if api_key else {}
    params = {
        "q": query,
        "query_by": "canonical_headword,headword,norm_headword,definition,variants",
        "per_page": 5,
    }
    t0 = time.perf_counter()
    r = httpx.get(url, params=params, headers=headers, timeout=5.0)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    if r.status_code != 200:
        return {"status": r.status_code, "ms": round(dt_ms, 2), "error": r.text[:200]}
    body = r.json()
    top_docs = []
    for h in body.get("hits", [])[:5]:
        doc = h.get("document") or {}
        top_docs.append(
            {
                "canonical_headword": doc.get("canonical_headword"),
                "headword": doc.get("headword"),
                "norm_headword": doc.get("norm_headword"),
            }
        )
    return {
        "status": 200,
        "ms": round(dt_ms, 2),
        "found": body.get("found"),
        "top5": top_docs,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--report", type=Path, default=Path("/tmp/diag_429_recall.json")
    )
    parser.add_argument(
        "--collection", default=os.getenv("TYPESENSE_COLLECTION", "omnisense_lexicon")
    )
    parser.add_argument("--relax-rate-limit", action="store_true", default=True)
    args = parser.parse_args()

    if args.relax_rate_limit:
        for k, v in (
            ("RATE_LIMIT_SANDBOX_BURST", "1000"),
            ("RATE_LIMIT_SANDBOX_SUSTAINED", "5000"),
            ("RATE_LIMIT_DEVELOPER_BURST", "1000"),
            ("RATE_LIMIT_DEVELOPER_SUSTAINED", "5000"),
        ):
            os.environ.setdefault(k, v)
    os.environ["TYPESENSE_COLLECTION"] = args.collection

    from fastapi.testclient import TestClient

    from main import app

    target_ids = {
        "km_monosyllable_cluster_tamruot",
        "km_coeng_and_zw_preserved",
        "km_coeng_and_zw_stripped",
        "en_anchor_computer",
        "th_leading_vowel_and_thanthakhat",
    }

    cases = json.loads(args.report.read_text(encoding="utf-8")).get("cases", [])
    selected = [c for c in cases if c.get("id") in target_ids]

    ts_host = os.getenv("TYPESENSE_HOST", "localhost")
    ts_port = os.getenv("TYPESENSE_PORT", "8108")
    ts_key = os.getenv("TYPESENSE_API_KEY", "")

    with TestClient(app) as client:
        for c in selected:
            q = c["query"]
            lang = c["lang"]
            t0 = time.perf_counter()
            resp = client.get(
                "/api/v1/dictionary/search", params={"q": q, "lang": lang, "limit": 5}
            )
            api_ms = (time.perf_counter() - t0) * 1000.0
            try:
                payload = resp.json()
            except (ValueError, TypeError):
                payload = {"raw_text": resp.text[:300]}

            data_obj = (
                payload.get("data") if isinstance(payload.get("data"), dict) else {}
            )
            results = payload.get("results") or data_obj.get("results") or []
            ts_top = inspect_typesense_top(q, args.collection, ts_host, ts_port, ts_key)

            print(f"=== id={c['id']} (lang={lang}) prev_ms={c.get('latency_ms')} ===")
            print(f"  query={q!r} | expected={c.get('expected')!r}")
            print(
                f"  API status={resp.status_code} ms={round(api_ms, 2)} outcome={payload.get('outcome')} env_status={payload.get('status')}"
            )
            print(
                f"  API resolved_variant={payload.get('resolved_variant') or data_obj.get('resolved_variant')} results_len={len(results)}"
            )
            if isinstance(results, list) and results:
                print(f"  API top1={results[0]}")
            print(f"  TS direct={ts_top}")


if __name__ == "__main__":
    main()
