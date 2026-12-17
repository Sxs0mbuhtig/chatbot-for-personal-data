#!/usr/bin/env python3
"""Pinpoint trailing '។' injection, inspect data.results, and check Typesense with .env loaded."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def load_dotenv_simple(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


def main() -> None:
    load_dotenv_simple(REPO_ROOT / ".env")

    for k, v in (
        ("RATE_LIMIT_SANDBOX_BURST", "1000"),
        ("RATE_LIMIT_SANDBOX_SUSTAINED", "5000"),
        ("RATE_LIMIT_DEVELOPER_BURST", "1000"),
        ("RATE_LIMIT_DEVELOPER_SUSTAINED", "5000"),
    ):
        os.environ.setdefault(k, v)
    os.environ.setdefault("TYPESENSE_COLLECTION", "omnisense_lexicon")

    # 1. Check normalizer functions directly if importable
    print("=== 1. Direct Normalizer Probe ===")
    try:
        import khmer_normalizer  # type: ignore

        for name in dir(khmer_normalizer):
            if "norm" in name or "clean" in name or "punct" in name or "strip" in name:
                fn = getattr(khmer_normalizer, name)
                if callable(fn):
                    try:
                        out_en = fn("Computer Linguistics")
                        out_km = fn("តំរួត")
                        print(
                            f"  khmer_normalizer.{name}: en->{out_en!r} | km->{out_km!r}"
                        )
                    except TypeError:
                        pass
    except (ImportError, AttributeError, RuntimeError, TypeError, ValueError) as exc:
        print(f"  khmer_normalizer check skipped/error: {exc}")

    # 2. Check API data.results & data.query
    print("\n=== 2. API data.results & data.query Check ===")
    from fastapi.testclient import TestClient

    from main import app

    probes = [
        ("តំរួត", "km", "តម្រួត"),
        ("ខ្មែរ\u200bសិក្សា", "km", "ខ្មែរសិក្សា"),
        ("Computer Linguistics", "en", "Computer Linguistics"),
        ("คอมพิวเตอร์", "th", "คอมพิวเตอร์"),
    ]

    with TestClient(app) as client:
        for q, lang, expected in probes:
            resp = client.get(
                "/api/v1/dictionary/search", params={"q": q, "lang": lang, "limit": 5}
            )
            body: dict[str, Any] = resp.json() if resp.status_code == 200 else {}
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            results = (
                data.get("results") if isinstance(data.get("results"), list) else []
            )
            data_blob = json.dumps(data, ensure_ascii=False)
            print(
                f"  q={q!r} lang={lang} -> data.query={data.get('query')!r} "
                f"status={data.get('status')} results_len={len(results)} "
                f"expected_in_data={expected in data_blob}"
            )
            if results:
                print(f"    top1={results[0]}")


if __name__ == "__main__":
    main()
