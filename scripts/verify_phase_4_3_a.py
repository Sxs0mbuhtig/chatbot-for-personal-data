from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, List, Set

# Enforce tight deterministic limits before importing `main` so sandbox hits 429 fast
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

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402


def _collect_all_paths(root_app: Any) -> List[str]:
    """Collect paths across top-level routes, included sub-routers, and mounted sub-apps."""
    paths: Set[str] = set()
    visited_apps: Set[int] = set()

    def _walk_routes(routes: Any, prefix: str = "") -> None:
        if not routes:
            return
        for route in routes:
            route_path = getattr(route, "path", None) or getattr(route, "path_format", None) or ""
            full_path = f"{prefix.rstrip('/')}/{route_path.lstrip('/')}" if route_path else prefix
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
    for candidate in ("/api/v1/dictionary/search", "/api/v1/translate", "/api/v1/multilingual"):
        resp = client.get(candidate, params={"q": "test", "term": "test"})
        if resp.status_code != 404:
            return candidate
    raise AssertionError("No public search/translate route found on main:app")


def _assert_429_contract(resp: Any, expected_tier: str) -> None:
    assert resp.status_code == 429, f"Expected 429 for {expected_tier}, got {resp.status_code}: {resp.text}"
    retry_after_raw = resp.headers.get("Retry-After")
    assert retry_after_raw is not None and retry_after_raw.isdigit() and int(retry_after_raw) >= 1, (
        f"Invalid Retry-After header for {expected_tier}: {retry_after_raw!r}"
    )
    assert resp.headers.get("X-RateLimit-Tier") == expected_tier
    assert resp.headers.get("X-RateLimit-Remaining") == "0"

    body = resp.json()
    assert body.get("outcome") == "rate-limited", f"Unexpected 429 outcome: {body}"
    assert body.get("reason") == "rate_limit_exceeded", f"Unexpected 429 reason: {body}"


def main() -> int:
    discovered_paths = _collect_all_paths(app)
    print(f"Discovered {len(discovered_paths)} routes/mounts on main:app:")
    for p in discovered_paths:
        print(f"  - {p}")

    for required_path in ("/health",):
        assert required_path in discovered_paths, f"Missing expected route {required_path} in {discovered_paths}"

    with TestClient(app) as client:
        public_path = _pick_public_route(client)

        # 1. Sandbox hits 429 with valid Retry-After and QueryResponseEnvelope
        sandbox_statuses: List[int] = []
        last_429 = None
        for _ in range(5):
            r = client.get(public_path, params={"q": "kpu", "term": "kpu"})
            sandbox_statuses.append(r.status_code)
            if r.status_code == 429:
                last_429 = r
                break

        assert 429 in sandbox_statuses, f"Expected sandbox to hit 429 on {public_path}, got {sandbox_statuses}"
        assert last_429 is not None
        _assert_429_contract(last_429, expected_tier="sandbox")

        # 2. Academic tier succeeds beyond sandbox burst limit (burst=4 -> 4 ok, 5th 429)
        acad_headers = {"X-API-Key": "acad_ci_verify_001"}
        for idx in range(4):
            r_acad = client.get(public_path, params={"q": "kpu", "term": "kpu"}, headers=acad_headers)
            assert r_acad.status_code == 200, (
                f"Academic request #{idx + 1} failed with {r_acad.status_code}: {r_acad.text}"
            )
            assert r_acad.headers.get("X-RateLimit-Tier") == "academic"
        r_acad_429 = client.get(public_path, params={"q": "kpu", "term": "kpu"}, headers=acad_headers)
        _assert_429_contract(r_acad_429, expected_tier="academic")

        # 3. Developer tier succeeds with higher burst quota (burst=6 -> 6 ok, 7th 429)
        dev_headers = {"X-API-Key": "km_dev_ci_verify_001"}
        for idx in range(6):
            r_dev = client.get(public_path, params={"q": "kpu", "term": "kpu"}, headers=dev_headers)
            assert r_dev.status_code == 200, (
                f"Developer request #{idx + 1} failed with {r_dev.status_code}: {r_dev.text}"
            )
            assert r_dev.headers.get("X-RateLimit-Tier") == "developer"
        r_dev_429 = client.get(public_path, params={"q": "kpu", "term": "kpu"}, headers=dev_headers)
        _assert_429_contract(r_dev_429, expected_tier="developer")

        # 4. Exempt/internal paths do not trigger 429 under repeated calls
        for _ in range(8):
            r_health = client.get("/health", headers={"X-Forwarded-For": f"10.0.0.{idx + 10}"})
            assert r_health.status_code == 200
            assert "X-RateLimit-Tier" not in r_health.headers

            # optional trigger probe if route exists
            r_trigger = client.post("/api/v1/events/trigger", json={"reason": "ci-phase-4-3-a"}) if "/api/v1/events/trigger" in discovered_paths else None
            if r_trigger is not None:             assert r_trigger.status_code in (200, 422, 500, 503) and r_trigger.status_code != 429
            if r_trigger is not None:             assert "X-RateLimit-Tier" not in r_trigger.headers

    print("Phase 4.3.A CI verification PASSED (sub-routes, 429 + Retry-After, sandbox/academic/developer tiers, exempt paths).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
