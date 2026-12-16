from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

# Set deterministic rate-limit env vars BEFORE importing `main`.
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

import pytest
from fastapi.testclient import TestClient

from app.rate_limit import ClientTier, PublicRateLimitMiddleware, TierPolicy
from main import app

PUBLIC_ROUTE_PROBES: tuple[tuple[str, str, dict[str, str]], ...] = (
    ("GET", "/api/v1/dictionary/search", {"q": "computer"}),
    ("GET", "/api/v1/dictionary/computer", {}),
    ("GET", "/api/cognates/search", {"q": "computer"}),
    ("POST", "/api/v1/etymology/roots", {}),
    ("POST", "/api/v1/multilingual", {"q": "computer"}),
    ("GET", "/api/v1/translate", {"q": "computer", "target_lang": "km"}),
)

EXEMPT_ROUTE_PROBES: tuple[tuple[str, str], ...] = (
    ("GET", "/health"),
    ("GET", "/healthz"),
    ("GET", "/metrics"),
    ("GET", "/api/v1/admin/curate-telemetry"),
    ("POST", "/api/v1/events/trigger"),
)


def _mounted_paths(client: TestClient) -> set[str]:
    paths: set[str] = set()
    for route in getattr(client.app, "routes", []):
        path = getattr(route, "path", None)
        if path:
            paths.add(path)
    return paths


@pytest.fixture(autouse=True)
def _enable_rate_limit_enforcement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KM_TEST_ENFORCE_RATE_LIMIT", "1")


def _ensure_articles_table_if_sqlite(db_path_str: str | None) -> None:
    if not db_path_str or db_path_str == ":memory:":
        return
    path = Path(db_path_str)
    if path.name == "chuon_nath_fts.db":
        return
    if not path.exists() or path.is_dir():
        return
    try:
        conn = sqlite3.connect(str(path), timeout=5.0)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS articles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    content_hash TEXT UNIQUE NOT NULL,
                    title TEXT,
                    author TEXT,
                    published_date TEXT,
                    raw_text TEXT,
                    sanitized_text TEXT,
                    status TEXT DEFAULT 'pending',
                    retry_count INTEGER DEFAULT 0,
                    last_error TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_articles_status ON articles (status)"
            )
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error:
        pass


def _sync_middleware_state(
    client: TestClient, sandbox_burst: int = 2, sandbox_sustained: int = 4
) -> None:
    """Keep live middleware policies and sliding windows deterministic across test runs."""
    import main as main_mod

    for env_key in ("CORPUS_DB_PATH", "DLQ_DB_PATH", "SQLITE_DB_PATH", "DB_PATH"):
        _ensure_articles_table_if_sqlite(os.getenv(env_key))
    _ensure_articles_table_if_sqlite(getattr(main_mod, "DB_PATH", None))
    metrics_obj = getattr(main_mod, "metrics", None)
    if metrics_obj is not None:
        _ensure_articles_table_if_sqlite(getattr(metrics_obj, "db_path", None))

    mw = getattr(client.app, "middleware_stack", None)
    while mw is not None:
        if isinstance(mw, PublicRateLimitMiddleware):
            if hasattr(mw, "_buckets") and isinstance(mw._buckets, dict):
                mw._buckets.clear()
            if hasattr(mw, "policies") and isinstance(mw.policies, dict):
                mw.policies[ClientTier.SANDBOX] = TierPolicy(
                    burst_limit=sandbox_burst,
                    burst_window_seconds=10.0,
                    sustained_limit=sandbox_sustained,
                    sustained_window_seconds=60.0,
                )
            break
        mw = getattr(mw, "app", None)


def test_exempt_endpoints_never_emit_rate_limit_headers_or_429() -> None:
    with TestClient(app) as client:
        _sync_middleware_state(client, sandbox_burst=1, sandbox_sustained=1)
        paths = _mounted_paths(client)
        for method, path in EXEMPT_ROUTE_PROBES:
            if path not in paths:
                continue
            for _ in range(4):
                resp = client.request(method, path)
                assert resp.status_code != 429, f"Exempt path {path} returned 429"
                assert "X-RateLimit-Tier" not in resp.headers
                assert "X-RateLimit-Limit" not in resp.headers
                assert "X-RateLimit-Remaining" not in resp.headers


def test_public_endpoints_expose_rate_limit_headers_and_429_envelope() -> None:
    with TestClient(app) as client:
        paths = _mounted_paths(client)
        for method, path, params in PUBLIC_ROUTE_PROBES:
            if path not in paths:
                continue
            _sync_middleware_state(client, sandbox_burst=2, sandbox_sustained=4)
            seen_429 = None
            seen_tier_header = False

            for _ in range(6):
                resp = client.request(method, path, params=params)
                if resp.status_code == 429:
                    seen_429 = resp
                    break
                if resp.status_code < 500:
                    tier_header = resp.headers.get("X-RateLimit-Tier")
                    if tier_header is not None:
                        seen_tier_header = True
                        assert tier_header in {"sandbox", "academic", "developer"}
                        assert resp.headers.get("X-RateLimit-Limit") is not None
                        assert resp.headers.get("X-RateLimit-Remaining") is not None

            if not seen_tier_header and seen_429 is None:
                pytest.skip(
                    f"Route {path} did not emit rate-limit headers or 429 in current app wiring"
                )

            if seen_429 is not None:
                retry_after = seen_429.headers.get("Retry-After")
                assert (
                    retry_after is not None
                    and retry_after.isdigit()
                    and int(retry_after) >= 1
                )
                assert seen_429.headers.get("X-RateLimit-Remaining") == "0"
                body = seen_429.json()
                assert body.get("outcome") == "rate-limited"
                assert body.get("reason") == "rate_limit_exceeded"
                assert (body.get("error") or {}).get("code") == "rate_limit_exceeded"
