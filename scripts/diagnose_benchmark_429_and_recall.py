#!/usr/bin/env python3
"""Read-only diagnostic for Phase 4.3 benchmark 429s, Typesense hits, and recall."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def load_cases(fixture_path: Path) -> list[dict[str, Any]]:
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("cases", "items", "benchmarks"):
            if isinstance(data.get(key), list):
                return data[key]
    raise ValueError(f"Unrecognized fixture structure in {fixture_path}")


def check_typesense_direct(
    query: str,
    expected: str | None,
    collection: str,
    host: str,
    port: str,
    api_key: str,
) -> dict[str, Any]:
    try:
        import httpx
    except ImportError:
        return {"ts_error": "httpx not installed"}

    base = f"http://{host}:{port}/collections/{collection}/documents/search"
    headers = {"X-TYPESENSE-API-KEY": api_key} if api_key else {}
    params = {
        "q": query,
        "query_by": "canonical_headword,headword,norm_headword,definition,variants",
        "per_page": 10,
    }
    try:
        r = httpx.get(base, params=params, headers=headers, timeout=5.0)
        if r.status_code != 200:
            return {
                "ts_status": r.status_code,
                "ts_hits": 0,
                "expected_in_top10": False,
            }
        payload = r.json()
        hits = payload.get("hits", [])
        extracted_texts: list[str] = []
        for h in hits:
            doc = h.get("document") or {}
            if isinstance(doc, dict):
                for fld in (
                    "canonical_headword",
                    "headword",
                    "norm_headword",
                    "definition",
                ):
                    val = doc.get(fld)
                    if isinstance(val, str):
                        extracted_texts.append(val)
                    elif isinstance(val, list):
                        extracted_texts.extend(str(x) for x in val)
        exp_present = bool(expected) and any(expected in t for t in extracted_texts)
        return {
            "ts_status": 200,
            "ts_hits": len(hits),
            "expected_in_top10": exp_present,
        }

    # catch (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
    except (OSError, KeyError, TypeError, httpx.HTTPError, ValueError) as exc:
        return {"ts_error": f"{type(exc).__name__}: {exc}"}


def run_diagnostic(
    fixture_path: Path,
    collection: str,
    max_cases: int,
    pace_ms: float,
    relax_rate_limit: bool,
) -> dict[str, Any]:
    if relax_rate_limit:
        # Raise limits in-process for this diagnostic run only
        os.environ["RATE_LIMIT_SANDBOX_BURST"] = os.environ.get(
            "RATE_LIMIT_SANDBOX_BURST", "1000"
        )
        os.environ["RATE_LIMIT_SANDBOX_SUSTAINED"] = os.environ.get(
            "RATE_LIMIT_SANDBOX_SUSTAINED", "5000"
        )
        os.environ["RATE_LIMIT_DEVELOPER_BURST"] = os.environ.get(
            "RATE_LIMIT_DEVELOPER_BURST", "1000"
        )
        os.environ["RATE_LIMIT_DEVELOPER_SUSTAINED"] = os.environ.get(
            "RATE_LIMIT_DEVELOPER_SUSTAINED", "5000"
        )

    os.environ["TYPESENSE_COLLECTION"] = collection

    from fastapi.testclient import TestClient

    from main import app

    cases = load_cases(fixture_path)[:max_cases]
    ts_host = os.getenv("TYPESENSE_HOST", "localhost")
    ts_port = os.getenv("TYPESENSE_PORT", "8108")
    ts_key = os.getenv("TYPESENSE_API_KEY", "")

    status_counts: Counter[int] = Counter()
    lang_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "total": 0,
            "200": 0,
            "429": 0,
            "other": 0,
            "hit_expected": 0,
            "ts_top10": 0,
        }
    )
    latencies_ms: list[float] = []
    details: list[dict[str, Any]] = []

    with TestClient(app) as client:
        for idx, case in enumerate(cases):
            case_id = str(case.get("id") or case.get("name") or f"case_{idx}")
            lang = str(case.get("lang") or case.get("language") or "unknown")
            query = str(case.get("query") or case.get("q") or "")
            expected = case.get("expected_canonical") or case.get("expected")

            t0 = time.perf_counter()
            resp = client.get(
                "/api/v1/dictionary/search",
                params={"q": query, "lang": lang, "limit": 5},
            )
            dt_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(dt_ms)

            status_counts[resp.status_code] += 1
            st = lang_stats[lang]
            st["total"] += 1

            found_expected = False
            hit_count = 0
            if resp.status_code == 200:
                st["200"] += 1
                try:
                    body = resp.json()
                except (ValueError, TypeError):
                    body = {}
                blob = json.dumps(body, ensure_ascii=False)
                results = (
                    body.get("results")
                    or body.get("items")
                    or body.get("data")
                    or (
                        body.get("data", {}).get("results")
                        if isinstance(body.get("data"), dict)
                        else []
                    )
                    or []
                )
                hit_count = len(results) if isinstance(results, list) else 0
                if expected and str(expected) in blob:
                    found_expected = True
                    st["hit_expected"] += 1
            elif resp.status_code == 429:
                st["429"] += 1
            else:
                st["other"] += 1

            ts_info = check_typesense_direct(
                query=query,
                expected=str(expected) if expected else None,
                collection=collection,
                host=ts_host,
                port=ts_port,
                api_key=ts_key,
            )
            if ts_info.get("expected_in_top10"):
                st["ts_top10"] += 1

            details.append(
                {
                    "id": case_id,
                    "lang": lang,
                    "query": query,
                    "expected": expected,
                    "http_status": resp.status_code,
                    "latency_ms": round(dt_ms, 2),
                    "api_hits": hit_count,
                    "found_expected_in_api": found_expected,
                    "typesense": ts_info,
                }
            )

            if pace_ms > 0:
                time.sleep(pace_ms / 1000.0)

    lat_sorted = sorted(latencies_ms)
    p50 = lat_sorted[len(lat_sorted) // 2] if lat_sorted else 0.0
    p95 = lat_sorted[int(len(lat_sorted) * 0.95)] if lat_sorted else 0.0

    return {
        "env": {
            "PUBLIC_RATE_LIMIT_ENABLED": os.getenv("PUBLIC_RATE_LIMIT_ENABLED"),
            "KM_TEST_ENFORCE_RATE_LIMIT": os.getenv("KM_TEST_ENFORCE_RATE_LIMIT"),
            "TYPESENSE_COLLECTION": collection,
            "relax_rate_limit": relax_rate_limit,
            "pace_ms": pace_ms,
        },
        "http_status_counts": dict(status_counts),
        "latency_summary_ms": {
            "p50": round(p50, 2),
            "p95": round(p95, 2),
            "count": len(latencies_ms),
        },
        "by_language": dict(lang_stats),
        "cases": details,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Diagnose 429s and recall in Phase 4.3 benchmark."
    )
    parser.add_argument(
        "--fixture",
        type=Path,
        default=REPO_ROOT / "benchmarks/fixtures/five_lang_benchmark_cases.json",
    )
    parser.add_argument(
        "--collection", default=os.getenv("TYPESENSE_COLLECTION", "omnisense_lexicon")
    )
    parser.add_argument("--max-cases", type=int, default=25)
    parser.add_argument(
        "--pace-ms", type=float, default=0.0, help="Sleep between requests (ms)"
    )
    parser.add_argument(
        "--relax-rate-limit",
        action="store_true",
        help="Set high burst/sustained env limits before importing main.app",
    )
    parser.add_argument("--out", type=Path, default=Path("/tmp/diag_429_recall.json"))
    args = parser.parse_args()

    report = run_diagnostic(
        fixture_path=args.fixture,
        collection=args.collection,
        max_cases=args.max_cases,
        pace_ms=args.pace_ms,
        relax_rate_limit=args.relax_rate_limit,
    )
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "cases"},
            ensure_ascii=False,
            indent=2,
        )
    )
    print(f"\nFull per-case report written to {args.out}")


if __name__ == "__main__":
    main()
