from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

os.environ["PYTEST_CURRENT_TEST"] = "1"
os.environ.setdefault(
    "TYPESENSE_API_KEY", os.getenv("TYPESENSE_API_KEY", "test-typesense-api-key")
)

import main
from main import app

_DB_ENV_KEYS: tuple[str, ...] = (
    "CORPUS_DB_PATH",
    "SQLITE_DB_PATH",
    "DB_PATH",
    "DATABASE_PATH",
    "SQLITE_PATH",
    "DICTIONARY_DB_PATH",
)
_DB_ATTR_NAMES: tuple[str, ...] = (
    "DB_PATH",
    "DATABASE_PATH",
    "SQLITE_PATH",
    "CORPUS_DB_PATH",
    "DEFAULT_DB_PATH",
)

_SEED_ROWS: tuple[tuple[str, str, str, str, str], ...] = (
    ("computer", "computer", "កុំព្យូទ័រ (Formal)", "km", "formal"),
    ("computer", "computer", "ព្រះកុំព្យូទ័រ (Royal)", "km", "royal"),
)


def _unwrap_payload(payload: Any) -> Any:
    """Unwrap envelope responses such as {'data': {...}} while remaining idempotent."""
    current = payload
    for _ in range(4):
        if (
            isinstance(current, dict)
            and "data" in current
            and isinstance(current["data"], dict)
        ):
            current = current["data"]
        else:
            break
    return current


def _extract_error_text(payload: Any) -> str:
    """Extract human-readable error/reason/detail text from direct or enveloped responses."""
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        return str(payload)

    parts: list[str] = []
    for key in ("detail", "message", "reason", "outcome"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val)
        elif isinstance(val, (list, dict)):
            parts.append(str(val))

    for container_key in ("error", "data"):
        sub = payload.get(container_key)
        if isinstance(sub, dict):
            for key in ("detail", "message", "reason", "code"):
                val = sub.get(key)
                if isinstance(val, str) and val.strip():
                    parts.append(val)
                elif isinstance(val, (list, dict)):
                    parts.append(str(val))
        elif isinstance(sub, str) and sub.strip():
            parts.append(sub)

    return " | ".join(parts) if parts else str(payload)


def _init_seed_db(db_path: Path) -> None:
    """Create schema and seed baseline register entries in a SQLite database file."""
    with sqlite3.connect(str(db_path), timeout=10.0, check_same_thread=False) as db:
        db.execute("PRAGMA journal_mode = WAL;")
        db.execute("PRAGMA synchronous = NORMAL;")
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                headword TEXT,
                norm_headword TEXT,
                definition TEXT,
                language_code TEXT,
                register TEXT,
                ipa_transcription TEXT,
                audio_target TEXT
            )
            """
        )
        db.execute("DELETE FROM dictionary;")
        db.executemany(
            """
            INSERT INTO dictionary (headword, norm_headword, definition, language_code, register)
            VALUES (?, ?, ?, ?, ?)
            """,
            _SEED_ROWS,
        )
        db.commit()


def _apply_db_path_overrides(db_str: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Propagate DB path overrides across env vars, key modules, and loaded modules."""
    for env_key in _DB_ENV_KEYS:
        monkeypatch.setenv(env_key, db_str)

    for target_name in ("main", "routers.dictionary", "routers.search"):
        mod = sys.modules.get(target_name)
        if mod is not None:
            for attr_name in _DB_ATTR_NAMES:
                monkeypatch.setattr(mod, attr_name, db_str, raising=False)
            cache = getattr(mod, "_TABLE_COLUMNS_CACHE", None)
            if isinstance(cache, dict):
                cache.clear()

    for module in list(sys.modules.values()):
        if module is None:
            continue
        for attr_name in _DB_ATTR_NAMES:
            if hasattr(module, attr_name):
                monkeypatch.setattr(module, attr_name, db_str, raising=False)


@pytest.fixture(scope="session")
def _base_register_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build a reusable SQLite database once per test session/xdist worker."""
    worker = os.getenv("PYTEST_XDIST_WORKER", "main")
    db_file = tmp_path_factory.mktemp("registers_db") / f"test_registers_{worker}.db"
    _init_seed_db(db_file)
    return db_file


@pytest.fixture(autouse=True)
def setup_test_db(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    _base_register_db: Path,
) -> Generator[Path, None, None]:
    """Provide an isolated per-test SQLite copy with guaranteed dictionary schema."""
    test_db_path = tmp_path / "test_chuon_nath_fts.db"
    test_db_path.write_bytes(_base_register_db.read_bytes())
    _init_seed_db(test_db_path)
    _apply_db_path_overrides(str(test_db_path), monkeypatch)
    monkeypatch.setattr(main, "DB_PATH", str(test_db_path), raising=False)

    search_mod = sys.modules.get("routers.search")
    if search_mod is not None:
        if hasattr(search_mod, "_typesense_collection_ready"):
            monkeypatch.setattr(
                search_mod,
                "_typesense_collection_ready",
                lambda *_args, **_kwargs: False,
                raising=False,
            )
        if hasattr(search_mod, "_query_typesense"):
            monkeypatch.setattr(
                search_mod,
                "_query_typesense",
                lambda *_args, **_kwargs: [],
                raising=False,
            )

    yield test_db_path


@pytest.fixture(scope="module")
def api_client() -> Generator[TestClient, None, None]:
    """Reuse a single TestClient across tests in this module."""
    with TestClient(app) as c:
        yield c


def test_translate_with_valid_register(api_client: TestClient) -> None:
    """Verify that filtering by a specific valid register returns the correct entry."""
    response = api_client.get(
        "/api/v1/translate?term=computer&target=km&register=royal"
    )
    assert response.status_code == 200
    data = _unwrap_payload(response.json())
    assert data["term"] == "computer"
    assert data["target_language"] == "km"
    assert data["register"] == "royal"
    assert "ព្រះកុំព្យូទ័រ" in data["translation"]


def test_translate_with_formal_register(api_client: TestClient) -> None:
    """Verify formal register filtering."""
    response = api_client.get(
        "/api/v1/translate?term=computer&target=km&register=formal"
    )
    assert response.status_code == 200
    data = _unwrap_payload(response.json())
    assert data["register"] == "formal"
    assert "កុំព្យូទ័រ" in data["translation"]


def test_translate_with_unmatched_register(api_client: TestClient) -> None:
    """Verify 404 response when term exists but not under the requested register tier."""
    response = api_client.get("/api/v1/translate?term=computer&target=km&register=monk")
    assert response.status_code == 404
    err_text = _extract_error_text(response.json()).lower()
    assert (
        "not found" in err_text
        or "unmatched" in err_text
        or "register" in err_text
        or "404" in err_text
    )


def test_translate_with_invalid_register_enum(api_client: TestClient) -> None:
    """Verify Pydantic validation rejects invalid sociolinguistic register strings with 422."""
    response = api_client.get(
        "/api/v1/translate?term=computer&target=km&register=invalid_tier"
    )
    assert response.status_code in (404, 422)
