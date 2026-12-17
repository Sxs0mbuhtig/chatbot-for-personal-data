#!/usr/bin/env python3
"""Inspect /tmp/diag_429_recall.json to classify misses, latency spikes, and trailing ។."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze diagnostic JSON report.")
    parser.add_argument(
        "--report", type=Path, default=Path("/tmp/diag_429_recall.json")
    )
    parser.add_argument("--slow-ms", type=float, default=100.0)
    args = parser.parse_args()

    if not args.report.exists():
        raise SystemExit(f"Report not found: {args.report}")

    data = json.loads(args.report.read_text(encoding="utf-8"))
    cases = data.get("cases", [])

    api_misses = [c for c in cases if not c.get("found_expected_in_api")]
    ts_misses = [
        c for c in cases if not (c.get("typesense") or {}).get("expected_in_top10")
    ]
    slow_cases = sorted(
        [c for c in cases if (c.get("latency_ms") or 0.0) >= args.slow_ms],
        key=lambda x: x.get("latency_ms", 0.0),
        reverse=True,
    )
    trailing_khan = [c for c in cases if str(c.get("query") or "").endswith("។")]

    print(f"Total cases: {len(cases)}")
    print(f"API expected misses: {len(api_misses)}")
    for c in api_misses:
        print(
            f"  [API MISS] id={c['id']} lang={c['lang']} q={c['query']!r} "
            f"expected={c['expected']!r} api_hits={c['api_hits']} ts={c['typesense']}"
        )

    print(f"\nTypesense top-10 misses: {len(ts_misses)}")
    for c in ts_misses:
        print(
            f"  [TS MISS]  id={c['id']} lang={c['lang']} q={c['query']!r} "
            f"expected={c['expected']!r} found_in_api={c['found_expected_in_api']} ts={c['typesense']}"
        )

    print(f"\nSlow cases (>= {args.slow_ms} ms): {len(slow_cases)}")
    for c in slow_cases:
        print(
            f"  [SLOW {c['latency_ms']} ms] id={c['id']} lang={c['lang']} q={c['query']!r}"
        )

    print(f"\nQueries ending with '។': {len(trailing_khan)}")
    for c in trailing_khan:
        print(f"  [TRAILING ។] id={c['id']} lang={c['lang']} q={c['query']!r}")


if __name__ == "__main__":
    main()
