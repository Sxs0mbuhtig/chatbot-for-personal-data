from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sqlite3
import sys
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass
class BenchmarkSummary:
    mode: str
    corpus_version: str
    snapshot_id: str
    top_k: int
    total_cases: int
    overall_recall: float
    by_language: dict[str, dict[str, Any]]
    latency_ms: dict[str, float]
    max_variants_observed: int
    passed: bool
    failed_cases: list[str]


def summary_to_dict(summary: BenchmarkSummary) -> dict[str, Any]:
    """Serialize BenchmarkSummary with deterministic corpus_version and snapshot_id pinning."""
    data = asdict(summary)
    data["timestamp"] = datetime.now(timezone.utc).isoformat()
    return data


def export_summary_json(summary: BenchmarkSummary, output_path: Path) -> Path:
    """Write benchmark summary (including corpus_version and snapshot_id) as UTF-8 JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = summary_to_dict(summary)
    output_path.write_text(
        json.dumps(rendered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return output_path


def export_summary_csv(summary: BenchmarkSummary, output_path: Path) -> Path:
    """Write per-language recall and latency/pinning rows as UTF-8 CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "mode",
        "corpus_version",
        "snapshot_id",
        "top_k",
        "lang",
        "hits",
        "total",
        "recall",
        "threshold",
        "lang_passed",
        "p50_ms",
        "p95_ms",
        "p99_ms",
        "max_variants_observed",
        "overall_passed",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for lang, stats in sorted(summary.by_language.items()):
            writer.writerow(
                {
                    "mode": summary.mode,
                    "corpus_version": summary.corpus_version,
                    "snapshot_id": summary.snapshot_id,
                    "top_k": summary.top_k,
                    "lang": lang,
                    "hits": stats.get("hits", 0),
                    "total": stats.get("total", 0),
                    "recall": stats.get("recall", 0.0),
                    "threshold": stats.get("threshold", 0.0),
                    "lang_passed": stats.get("passed", False),
                    "p50_ms": summary.latency_ms.get("p50_ms", 0.0),
                    "p95_ms": summary.latency_ms.get("p95_ms", 0.0),
                    "p99_ms": summary.latency_ms.get("p99_ms", 0.0),
                    "max_variants_observed": summary.max_variants_observed,
                    "overall_passed": summary.passed,
                }
            )
    return output_path


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 4)
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo), 4)


def _compute_snapshot_id(fixtures_path: Path, corpus_version: str, mode: str) -> str:
    raw = fixtures_path.read_bytes()
    payload = f"{corpus_version}\n{mode}\n".encode() + raw
    digest = hashlib.sha256(payload).hexdigest()
    return f"sha256:{digest[:16]}"


def _load_normalizer():
    try:
        from services.normalization import (  # type: ignore[import-not-found]
            normalize_text,
            split_grapheme_clusters,
            truncate_graphemes,
        )

        return normalize_text, split_grapheme_clusters, truncate_graphemes
    except ImportError:

        def _fallback_normalize(
            text: str,
            lang: str = "km",
            *,
            tone_sensitive: bool = True,
            preserve_zw: bool = True,
            casefold_en: bool = False,
        ) -> str:
            _ = lang
            nfc = unicodedata.normalize("NFC", text or "")
            if not preserve_zw:
                nfc = "".join(
                    ch for ch in nfc if ch not in {"\u200b", "\u200c", "\u200d"}
                )
            if not tone_sensitive:
                decomposed = unicodedata.normalize("NFD", nfc)
                nfc = unicodedata.normalize(
                    "NFC",
                    "".join(
                        ch for ch in decomposed if unicodedata.category(ch) != "Mn"
                    ),
                )
            return nfc.casefold() if casefold_en else nfc

        def _fallback_clusters(text: str, lang: str | None = None) -> list[str]:
            _ = lang
            return list(text or "")

        def _fallback_truncate(
            text: str,
            max_clusters: int,
            *,
            suffix: str = "…",
            lang: str | None = None,
        ) -> str:
            clusters = _fallback_clusters(text, lang=lang)
            if len(clusters) <= max_clusters:
                return "".join(clusters)
            return "".join(clusters[:max_clusters]) + suffix

        return _fallback_normalize, _fallback_clusters, _fallback_truncate


def _load_variant_generator():
    try:
        from variant_generator import (  # type: ignore[import-not-found]
            generate_tier2_variants,
            normalize_khmer_query,
        )

        return generate_tier2_variants, normalize_khmer_query
    except ImportError:
        return None, None


def _seed_isolated_sqlite(db_path: Path, cases: list[dict[str, Any]]) -> None:
    """Populate an isolated temporary SQLite DB for sqlite-lookup mode without touching chuon_nath_fts.db."""
    resolved = db_path.resolve()
    if resolved.name == "chuon_nath_fts.db":
        raise ValueError("Refusing to write benchmark seed rows into chuon_nath_fts.db")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                headword TEXT NOT NULL,
                norm_headword TEXT NOT NULL,
                canonical_headword TEXT,
                definition TEXT,
                target_lang TEXT
            )
            """
        )
        conn.execute("DELETE FROM dictionary")
        seen: set[tuple[str, str]] = set()
        for case in cases:
            lang = str(case.get("lang") or "km")
            canonical = unicodedata.normalize(
                "NFC",
                str(case.get("expected_canonical") or case.get("query") or "").strip(),
            )
            query_norm = unicodedata.normalize(
                "NFC",
                str(case.get("query") or canonical).strip(),
            )
            if not canonical:
                continue
            key = (lang, canonical)
            if key in seen:
                continue
            seen.add(key)
            conn.execute(
                """
                INSERT INTO dictionary (headword, norm_headword, canonical_headword, definition, target_lang)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    canonical,
                    query_norm or canonical,
                    canonical,
                    json.dumps(
                        {"en": f"Benchmark entry ({case.get('id', canonical)})"},
                        ensure_ascii=False,
                    ),
                    lang,
                ),
            )
        conn.commit()


def _sqlite_lookup_candidates(
    db_path: Path,
    query: str,
    lang: str,
    top_k: int,
    variants: list[str],
) -> list[str]:
    candidates: list[str] = []
    terms: list[str] = [query.strip(), unicodedata.normalize("NFC", query.strip())]
    for v in variants:
        if v and v not in terms:
            terms.append(v)

    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        for term in terms:
            if not term:
                continue
            rows = conn.execute(
                """
                SELECT headword, norm_headword, canonical_headword
                FROM dictionary
                WHERE (target_lang = ? OR target_lang IS NULL)
                  AND (
                    headword = ?
                    OR norm_headword = ?
                    OR canonical_headword = ?
                    OR headword LIKE ?
                  )
                LIMIT ?
                """,
                (lang, term, term, term, f"%{term}%", top_k),
            ).fetchall()
            for row in rows:
                for col in ("canonical_headword", "norm_headword", "headword"):
                    val = row[col]
                    if val and val not in candidates:
                        candidates.append(str(val))
            if len(candidates) >= top_k:
                break
    return candidates[:top_k]


def _resolve_test_search_path(
    client: Any, preferred_prefix: str | None = None
) -> str | None:
    try:
        from tests.route_discovery_helpers import (  # type: ignore[import-not-found]
            _find_registered_dictionary_search_path,
        )

        found = _find_registered_dictionary_search_path(client)
        if found:
            return found
    except ImportError:
        pass

    candidates = [
        "/api/v1/dictionary/search",
        "/dictionary/search",
        "/api/v1/search",
    ]
    if preferred_prefix:
        clean_prefix = "/" + preferred_prefix.strip("/")
        candidates.insert(0, f"{clean_prefix}/dictionary/search")
        candidates.insert(1, f"{clean_prefix}/search")

    app = getattr(client, "app", None)
    routes = getattr(app, "routes", None) or []
    registered_paths = {
        getattr(r, "path", "") for r in routes if getattr(r, "path", "")
    }
    for path in candidates:
        if path in registered_paths:
            return path
    return candidates[0] if registered_paths else None


def _build_fastapi_client(
    db_path: Path,
    typesense_collection: str | None = None,
):
    from fastapi.testclient import TestClient

    db_str = str(db_path)
    os.environ["CORPUS_DB_PATH"] = db_str
    os.environ["DB_PATH"] = db_str
    if typesense_collection:
        os.environ["TYPESENSE_COLLECTION"] = typesense_collection

    import importlib

    main_mod = importlib.import_module("main")
    for attr in ("DB_PATH", "CORPUS_DB_PATH"):
        if hasattr(main_mod, attr):
            setattr(main_mod, attr, db_str)

    try:
        search_mod = importlib.import_module("routers.search")
        for attr in ("DB_PATH", "CORPUS_DB_PATH"):
            if hasattr(search_mod, attr):
                setattr(search_mod, attr, db_str)
        if typesense_collection and hasattr(search_mod, "_TS_COLLECTION_NAME"):
            search_mod._TS_COLLECTION_NAME = typesense_collection
        if hasattr(search_mod, "_TABLE_COLUMNS_CACHE") and isinstance(
            search_mod._TABLE_COLUMNS_CACHE, dict
        ):
            search_mod._TABLE_COLUMNS_CACHE.clear()
        if hasattr(search_mod, "_ts_collection_state") and isinstance(
            search_mod._ts_collection_state, dict
        ):
            search_mod._ts_collection_state.clear()
    except ImportError:
        pass

    app = getattr(main_mod, "app", None)
    if app is None:
        raise RuntimeError("Could not locate FastAPI `app` in main.py")
    return TestClient(app)


def run_benchmark(
    fixtures_path: Path,
    *,
    mode: str = "normalization",
    corpus_version: str = "phase4.3-dev",
    iterations: int = 5,
    warmup_iterations: int = 1,
    top_k: int = 5,
    db_path: Path | None = None,
    typesense_collection: str | None = None,
    api_prefix: str | None = None,
) -> BenchmarkSummary:
    valid_modes = {"normalization", "sqlite-lookup", "api-client"}
    if mode not in valid_modes:
        raise ValueError(
            f"Unsupported benchmark mode '{mode}'. Expected one of {sorted(valid_modes)}"
        )

    payload = json.loads(fixtures_path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = payload.get("cases", [])
    thresholds: dict[str, Any] = payload.get("thresholds", {})

    min_km_recall = float(thresholds.get("min_km_tier2_recall", 0.95))
    max_variants_cap = int(thresholds.get("max_variants_per_query", 10))
    min_other_recall = float(thresholds.get("min_other_lang_recall", 0.95))
    max_p50_ms = float(thresholds.get("max_p50_ms", 25.0))
    max_p95_ms = float(thresholds.get("max_p95_ms", 100.0))

    if os.getenv("PYTEST_XDIST_WORKER"):
        max_p50_ms += 10.0

    normalize_text, split_grapheme_clusters, truncate_graphemes = _load_normalizer()
    generate_tier2_variants, _ = _load_variant_generator()

    temp_dir: tempfile.TemporaryDirectory[str] | None = None
    effective_db_path: Path | None = None
    api_client = None
    search_path: str | None = None

    if mode in {"sqlite-lookup", "api-client"}:
        if db_path is None:
            temp_dir = tempfile.TemporaryDirectory(prefix="km_lexicon_bench_")
            effective_db_path = Path(temp_dir.name) / "bench_corpus.db"
        else:
            effective_db_path = db_path
        _seed_isolated_sqlite(effective_db_path, cases)

    if mode == "api-client":
        assert effective_db_path is not None
        api_client = _build_fastapi_client(
            effective_db_path, typesense_collection=typesense_collection
        )
        search_path = _resolve_test_search_path(api_client, preferred_prefix=api_prefix)

    zw_chars = {"\u200b", "\u200c", "\u200d"}

    def _strip_zw(s: str) -> str:
        return "".join(ch for ch in s if ch not in zw_chars)

    def _eval_once(case: dict[str, Any]) -> tuple[bool, int, str]:
        case_id = str(case.get("id", "unknown"))
        lang = str(case["lang"])
        query = str(case["query"])
        preserve_zw = bool(case.get("preserve_zw", True))

        nfd_query = unicodedata.normalize("NFD", query)
        norm_sensitive = normalize_text(
            nfd_query, lang=lang, tone_sensitive=True, preserve_zw=preserve_zw
        )
        norm_insensitive = normalize_text(
            nfd_query, lang=lang, tone_sensitive=False, preserve_zw=preserve_zw
        )

        expected_sensitive = unicodedata.normalize(
            "NFC", str(case["expected_tone_sensitive"])
        )
        raw_expected_insensitive = unicodedata.normalize(
            "NFC", str(case["expected_tone_insensitive"])
        )
        expected_insensitive = (
            raw_expected_insensitive
            if preserve_zw
            else _strip_zw(raw_expected_insensitive)
        )
        expected_canonical = unicodedata.normalize(
            "NFC", str(case.get("expected_canonical") or expected_sensitive)
        )

        clusters = split_grapheme_clusters(norm_sensitive, lang=lang)
        truncated = truncate_graphemes(
            norm_sensitive, max(1, len(clusters)), suffix="", lang=lang
        )

        variants: list[str] = []
        variants_count = 0
        if lang == "km" and callable(generate_tier2_variants):
            raw_variants = generate_tier2_variants(query)
            if isinstance(raw_variants, (list, tuple, set)):
                variants = [str(v) for v in raw_variants]
                variants_count = len(variants)

        if norm_sensitive != expected_sensitive:
            return (
                False,
                variants_count,
                f"{case_id}: norm_sensitive={norm_sensitive!r} != {expected_sensitive!r}",
            )
        if norm_insensitive != expected_insensitive:
            return (
                False,
                variants_count,
                f"{case_id}: norm_insensitive={norm_insensitive!r} != {expected_insensitive!r}",
            )
        if truncated != norm_sensitive:
            return (
                False,
                variants_count,
                f"{case_id}: truncated={truncated!r} != {norm_sensitive!r}",
            )
        if variants_count > max_variants_cap:
            return (
                False,
                variants_count,
                f"{case_id}: variants_count={variants_count} > {max_variants_cap}",
            )

        if mode == "normalization":
            return True, variants_count, ""

        if mode == "sqlite-lookup":
            assert effective_db_path is not None
            hits = _sqlite_lookup_candidates(
                effective_db_path, query, lang, top_k, variants
            )
            matched = expected_canonical in hits or any(
                unicodedata.normalize("NFC", h) == expected_canonical for h in hits
            )
            if not matched:
                return (
                    False,
                    variants_count,
                    f"{case_id}: expected_canonical={expected_canonical!r} not in sqlite hits={hits!r}",
                )
            return True, variants_count, ""

        # api-client mode
        if api_client is None or not search_path:
            return (
                False,
                variants_count,
                f"{case_id}: api_client or search_path unavailable",
            )

        resp = api_client.get(
            search_path, params={"q": query, "lang": lang, "limit": top_k}
        )
        if resp.status_code != 200:
            return False, variants_count, f"{case_id}: HTTP {resp.status_code}"

        body = resp.json() if hasattr(resp, "json") else {}
        if not isinstance(body, dict) or body.get("outcome") != "permitted":
            return False, variants_count, f"{case_id}: outcome={body.get('outcome')!r}"

        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        raw_items = data.get("results")
        if not isinstance(raw_items, list):
            raw_items = (
                data.get("entries") if isinstance(data.get("entries"), list) else []
            )

        top_items = raw_items[:top_k]
        for item in top_items:
            if not isinstance(item, dict):
                continue
            for field in ("canonical_headword", "norm_headword", "headword"):
                val = item.get(field)
                if (
                    isinstance(val, str)
                    and unicodedata.normalize("NFC", val) == expected_canonical
                ):
                    return True, variants_count, ""

        resolved = data.get("resolved_variant")
        if (
            isinstance(resolved, str)
            and unicodedata.normalize("NFC", resolved) == expected_canonical
        ):
            return True, variants_count, ""

        return (
            False,
            variants_count,
            f"{case_id}: expected_canonical={expected_canonical!r} not found in API response",
        )

    failed_cases: list[str] = []
    seen_failed_reasons: set[str] = set()

    try:
        for _ in range(max(0, warmup_iterations)):
            for case in cases:
                _eval_once(case)

        per_lang_hits: dict[str, int] = {}
        per_lang_total: dict[str, int] = {}
        steady_latencies_ms: list[float] = []
        max_variants_observed = 0

        for _ in range(max(1, iterations)):
            for case in cases:
                lang = str(case["lang"])
                per_lang_total[lang] = per_lang_total.get(lang, 0) + 1
                t0 = time.perf_counter()
                ok, v_count, reason = _eval_once(case)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                steady_latencies_ms.append(elapsed_ms)
                max_variants_observed = max(max_variants_observed, v_count)
                if ok:
                    per_lang_hits[lang] = per_lang_hits.get(lang, 0) + 1
                elif reason and reason not in seen_failed_reasons:
                    seen_failed_reasons.add(reason)
                    failed_cases.append(reason)
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    by_language: dict[str, dict[str, Any]] = {}
    total_hits = 0
    total_runs = 0
    lang_gates_ok = True

    for lang, total in sorted(per_lang_total.items()):
        hits = per_lang_hits.get(lang, 0)
        recall = round(hits / total, 4) if total else 0.0
        total_hits += hits
        total_runs += total
        threshold = min_km_recall if lang == "km" else min_other_recall
        lang_ok = recall >= threshold
        if not lang_ok:
            lang_gates_ok = False
        by_language[lang] = {
            "hits": hits,
            "total": total,
            "recall": recall,
            "threshold": threshold,
            "passed": lang_ok,
        }

    overall_recall = round(total_hits / total_runs, 4) if total_runs else 0.0
    latency_summary = {
        "p50_ms": _percentile(steady_latencies_ms, 50.0),
        "p95_ms": _percentile(steady_latencies_ms, 95.0),
        "p99_ms": _percentile(steady_latencies_ms, 99.0),
        "max_p50_budget_ms": max_p50_ms,
        "max_p95_budget_ms": max_p95_ms,
    }

    passed = (
        lang_gates_ok
        and max_variants_observed <= max_variants_cap
        and latency_summary["p50_ms"] <= max_p50_ms
        and latency_summary["p95_ms"] <= max_p95_ms
    )

    return BenchmarkSummary(
        mode=mode,
        corpus_version=corpus_version,
        snapshot_id=_compute_snapshot_id(fixtures_path, corpus_version, mode),
        top_k=top_k,
        total_cases=len(cases),
        overall_recall=overall_recall,
        by_language=by_language,
        latency_ms=latency_summary,
        max_variants_observed=max_variants_observed,
        passed=passed,
        failed_cases=failed_cases,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run Phase 4.3 five-language benchmark."
    )
    parser.add_argument(
        "--fixtures",
        type=Path,
        default=REPO_ROOT
        / "benchmarks"
        / "fixtures"
        / "five_lang_benchmark_cases.json",
    )
    parser.add_argument(
        "--mode",
        choices=["normalization", "sqlite-lookup", "api-client"],
        default="normalization",
    )
    parser.add_argument(
        "--corpus-version", default=os.getenv("CORPUS_VERSION", "phase4.3-dev")
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument(
        "--typesense-collection", default=os.getenv("TYPESENSE_COLLECTION", None)
    )
    parser.add_argument("--api-prefix", default=None)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--output-json", type=Path, default=None)
    args = parser.parse_args()

    summary = run_benchmark(
        args.fixtures,
        mode=args.mode,
        corpus_version=args.corpus_version,
        iterations=args.iterations,
        warmup_iterations=args.warmup,
        top_k=args.top_k,
        db_path=args.db_path,
        typesense_collection=args.typesense_collection,
        api_prefix=args.api_prefix,
    )
    rendered = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": summary.mode,
        "corpus_version": summary.corpus_version,
        "snapshot_id": summary.snapshot_id,
        "top_k": summary.top_k,
        "total_cases": summary.total_cases,
        "overall_recall": summary.overall_recall,
        "by_language": summary.by_language,
        "latency_ms": summary.latency_ms,
        "max_variants_observed": summary.max_variants_observed,
        "passed": summary.passed,
        "failed_cases": summary.failed_cases,
    }
    output_text = json.dumps(rendered, indent=2, ensure_ascii=False)
    print(output_text)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(output_text + "\n", encoding="utf-8")
    return 0 if summary.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
