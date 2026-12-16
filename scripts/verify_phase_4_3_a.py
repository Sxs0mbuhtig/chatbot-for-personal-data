from __future__ import annotations

import argparse
import json
import os
import sys
import unicodedata
from pathlib import Path
from typing import Any

# Enforce tight deterministic limits before importing `main` so sandbox hits 429 fast.
os.environ.setdefault("PUBLIC_RATE_LIMIT_ENABLED", "true")
os.environ.setdefault("RATE_LIMIT_SANDBOX_BURST", "2")
os.environ.setdefault("RATE_LIMIT_SANDBOX_BURST_WINDOW", "10.0")
os.environ.setdefault("RATE_LIMIT_SANDBOX_SUSTAINED", "4")
os.environ.setdefault("RATE_LIMIT_SANDBOX_SUSTAINED_WINDOW", "60.0")
os.environ.setdefault("RATE_LIMIT_ACADEMIC_BURST", "4")
os.environ.setdefault("RATE_LIMIT_ACADEMIC_BURST_WINDOW", "10.0")
os.environ.setdefault("RATE_LIMIT_ACADEMIC_SUSTAINED", "8")
os.environ.setdefault("RATE_LIMIT_ACADEMIC_SUSTAINED_WINDOW", "60.0")
os.environ.setdefault("RATE_LIMIT_DEVELOPER_BURST", "6")
os.environ.setdefault("RATE_LIMIT_DEVELOPER_BURST_WINDOW", "10.0")
os.environ.setdefault("RATE_LIMIT_DEVELOPER_SUSTAINED", "12")
os.environ.setdefault("RATE_LIMIT_DEVELOPER_SUSTAINED_WINDOW", "60.0")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient

from main import app

SUPPORTED_PHASE_4_3_SAMPLES: tuple[tuple[str, str], ...] = (
    ("km", "កុមព្យូទ័រ"),
    ("th", "คอมพิวเตอร์"),
    ("lo", "ຄອມພິວເຕີ"),
    ("vi", "máy tính"),
    ("en", "computer"),
)


def _collect_all_paths(root_app: Any) -> list[str]:
    """Collect paths across top-level routes, included sub-routers, and mounted sub-apps."""
    paths: set[str] = set()
    visited_apps: set[int] = set()

    def _walk_routes(routes: Any, prefix: str = "") -> None:
        if not routes:
            return
        for route in routes:
            route_path = (
                getattr(route, "path", None)
                or getattr(route, "path_format", None)
                or ""
            )
            full_path = (
                f"{prefix.rstrip('/')}/{route_path.lstrip('/')}"
                if route_path
                else prefix
            )
            if full_path:
                paths.add(full_path if full_path.startswith("/") else f"/{full_path}")

            nested_routes = getattr(route, "routes", None)
            if nested_routes:
                _walk_routes(nested_routes, full_path)

            sub_app = getattr(route, "app", None)
            if sub_app is not None and id(sub_app) not in visited_apps:
                visited_apps.add(id(sub_app))
                _walk_routes(getattr(sub_app, "routes", None), full_path)

    visited_apps.add(id(root_app))
    _walk_routes(getattr(root_app, "routes", None), "")
    return sorted(paths)


def _pick_public_route(client: TestClient) -> str:
    for candidate in (
        "/api/v1/dictionary/search",
        "/api/v1/translate",
        "/api/v1/multilingual",
    ):
        resp = client.get(candidate, params={"q": "test", "term": "test"})
        if resp.status_code != 404:
            return candidate
    raise AssertionError("No public search/translate route found on main:app")


def _assert_rate_limit_headers_on_ok(resp: Any, expected_tier: str) -> None:
    assert resp.headers.get("X-RateLimit-Tier") == expected_tier, (
        f"Expected X-RateLimit-Tier={expected_tier!r}, got {resp.headers.get('X-RateLimit-Tier')!r}"
    )
    limit_raw = resp.headers.get("X-RateLimit-Limit")
    remaining_raw = resp.headers.get("X-RateLimit-Remaining")
    if limit_raw is not None:
        assert limit_raw.isdigit() and int(limit_raw) >= 1, (
            f"Invalid X-RateLimit-Limit: {limit_raw!r}"
        )
    if remaining_raw is not None:
        assert remaining_raw.isdigit() and int(remaining_raw) >= 0, (
            f"Invalid X-RateLimit-Remaining: {remaining_raw!r}"
        )


def _assert_429_contract(resp: Any, expected_tier: str) -> None:
    assert resp.status_code == 429, (
        f"Expected 429 for {expected_tier}, got {resp.status_code}: {resp.text}"
    )
    retry_after_raw = resp.headers.get("Retry-After")
    assert (
        retry_after_raw is not None
        and retry_after_raw.isdigit()
        and int(retry_after_raw) >= 1
    ), f"Invalid Retry-After header for {expected_tier}: {retry_after_raw!r}"
    assert resp.headers.get("X-RateLimit-Tier") == expected_tier
    assert resp.headers.get("X-RateLimit-Remaining") == "0"

    body = resp.json()
    assert isinstance(body, dict), f"Expected JSON object body on 429, got {type(body)}"
    assert body.get("outcome") == "rate-limited", f"Unexpected 429 outcome: {body}"
    assert body.get("reason") == "rate_limit_exceeded", f"Unexpected 429 reason: {body}"
    if "error" in body and body["error"] is not None:
        assert isinstance(body["error"], dict), (
            f"Expected error object, got {body['error']!r}"
        )


def _verify_openapi_contract(
    client: TestClient, discovered_paths: list[str]
) -> dict[str, Any]:
    assert "/openapi.json" in discovered_paths, (
        "Missing /openapi.json route on main:app"
    )
    resp = client.get("/openapi.json")
    assert resp.status_code == 200, (
        f"Expected 200 from /openapi.json, got {resp.status_code}"
    )
    spec = resp.json()
    assert isinstance(spec, dict)
    assert str(spec.get("openapi", "")).startswith("3."), (
        f"Expected OpenAPI 3.x spec, got {spec.get('openapi')!r}"
    )
    spec_paths = spec.get("paths") or {}
    assert len(spec_paths) > 0, "OpenAPI paths object is empty"
    return {
        "openapi_version": spec.get("openapi"),
        "documented_path_count": len(spec_paths),
    }


def _verify_phase_4_3_multilingual_samples(
    client: TestClient, discovered_paths: list[str]
) -> dict[str, Any]:
    checked_langs: list[str] = []
    candidate_endpoints = [
        p
        for p in (
            "/api/v1/multilingual",
            "/api/v1/translate",
            "/api/v1/dictionary/search",
            "/api/cognates/search",
        )
        if p in discovered_paths
    ]
    assert candidate_endpoints, "No multilingual/search/cognate endpoint discovered"

    for lang_code, sample_text in SUPPORTED_PHASE_4_3_SAMPLES:
        nfc_sample = unicodedata.normalize("NFC", sample_text)
        assert nfc_sample, f"Empty normalized sample for {lang_code}"
        for endpoint in candidate_endpoints:
            resp = client.get(
                endpoint,
                params={
                    "q": nfc_sample,
                    "term": nfc_sample,
                    "text": nfc_sample,
                    "lang": lang_code,
                    "target_lang": lang_code,
                },
            )
            assert resp.status_code != 500, (
                f"Server 500 on {endpoint} for lang={lang_code} ({nfc_sample!r}): {resp.text}"
            )
        checked_langs.append(lang_code)

    return {
        "languages": checked_langs,
        "endpoints_probed": candidate_endpoints,
    }


def run_verification(report_path: Path | None = None) -> dict[str, Any]:
    discovered_paths = _collect_all_paths(app)
    print(f"Discovered {len(discovered_paths)} routes/mounts on main:app:")
    for p in discovered_paths:
        print(f"  - {p}")

    for required_path in ("/health",):
        assert required_path in discovered_paths, (
            f"Missing expected route {required_path} in {discovered_paths}"
        )

    summary: dict[str, Any] = {
        "discovered_route_count": len(discovered_paths),
        "discovered_routes": discovered_paths,
    }

    with TestClient(app) as client:
        summary["openapi"] = _verify_openapi_contract(client, discovered_paths)
        summary["multilingual"] = _verify_phase_4_3_multilingual_samples(
            client, discovered_paths
        )

        public_path = _pick_public_route(client)
        summary["public_rate_limit_route"] = public_path

        # 1. Sandbox hits 429 with valid Retry-After and QueryResponseEnvelope.
        sandbox_statuses: list[int] = []
        last_429 = None
        for _ in range(5):
            r = client.get(public_path, params={"q": "kpu", "term": "kpu"})
            sandbox_statuses.append(r.status_code)
            if r.status_code == 200:
                _assert_rate_limit_headers_on_ok(r, expected_tier="sandbox")
            if r.status_code == 429:
                last_429 = r
                break

        assert 429 in sandbox_statuses, (
            f"Expected sandbox to hit 429 on {public_path}, got {sandbox_statuses}"
        )
        assert last_429 is not None
        _assert_429_contract(last_429, expected_tier="sandbox")

        # 2. Academic tier succeeds beyond sandbox burst limit (burst=4 -> 4 ok, 5th 429).
        acad_headers = {"X-API-Key": "acad_ci_verify_001"}
        for idx in range(4):
            r_acad = client.get(
                public_path, params={"q": "kpu", "term": "kpu"}, headers=acad_headers
            )
            assert r_acad.status_code == 200, (
                f"Academic request #{idx + 1} failed with {r_acad.status_code}: {r_acad.text}"
            )
            _assert_rate_limit_headers_on_ok(r_acad, expected_tier="academic")
        r_acad_429 = client.get(
            public_path, params={"q": "kpu", "term": "kpu"}, headers=acad_headers
        )
        _assert_429_contract(r_acad_429, expected_tier="academic")

        # 3. Developer tier succeeds with higher burst quota (burst=6 -> 6 ok, 7th 429).
        dev_headers = {"X-API-Key": "km_dev_ci_verify_001"}
        for idx in range(6):
            r_dev = client.get(
                public_path, params={"q": "kpu", "term": "kpu"}, headers=dev_headers
            )
            assert r_dev.status_code == 200, (
                f"Developer request #{idx + 1} failed with {r_dev.status_code}: {r_dev.text}"
            )
            _assert_rate_limit_headers_on_ok(r_dev, expected_tier="developer")
        r_dev_429 = client.get(
            public_path, params={"q": "kpu", "term": "kpu"}, headers=dev_headers
        )
        _assert_429_contract(r_dev_429, expected_tier="developer")

        # 4. Exempt/internal paths do not trigger 429 under repeated calls.
        for idx in range(8):
            r_health = client.get(
                "/health", headers={"X-Forwarded-For": f"10.0.0.{idx + 10}"}
            )
            assert r_health.status_code == 200
            assert "X-RateLimit-Tier" not in r_health.headers

            if "/api/v1/events/trigger" in discovered_paths:
                r_trigger = client.post(
                    "/api/v1/events/trigger", json={"reason": "ci-phase-4-3-a"}
                )
                assert (
                    r_trigger.status_code in (200, 422, 500, 503)
                    and r_trigger.status_code != 429
                )
                assert "X-RateLimit-Tier" not in r_trigger.headers

    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    print(
        "Phase 4.2 & 4.3 verification PASSED "
        "(openapi 3.x, km/th/lo/vi/en probes, 429 + Retry-After, sandbox/academic/developer tiers, exempt paths)."
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify Phase 4.2 API/rate-limit contract and Phase 4.3 multilingual probes."
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="Optional path to write a structured JSON verification report.",
    )
    args = parser.parse_args(argv)
    run_verification(report_path=args.json_report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
