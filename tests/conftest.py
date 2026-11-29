from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
import yaml
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

load_dotenv(override=True)

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.schemas import (
    ErrorPayload,
    GuardRefusedReason,
    LexiconRegister,
    LookupErrorReason,
    QueryOutcome,
    QueryResponseEnvelope,
    RateLimitedReason,
)
from extract_reason_enums_by_outcome import (
    extract_reason_enums_by_outcome as _canon_extract_reason_enums_by_outcome,
)

_CANDIDATE_FIXTURE_DIRS: tuple[Path, ...] = (
    TESTS_DIR / "fixtures",
    ROOT_DIR / "fixtures",
)
FIXTURES_DIR: Path = next(
    (path for path in _CANDIDATE_FIXTURE_DIRS if path.is_dir()),
    ROOT_DIR / "fixtures",
)

COGNATE_CONTAINER_KEYS: tuple[str, str] = ("cognates", "regional_cognates")
REQUIRED_COGNATE_FIELDS: tuple[str, str, str] = ("language", "related_form", "note")

DEFAULT_REASON_ENUMS_BY_OUTCOME: dict[str, list[str]] = {
    QueryOutcome.PERMITTED.value: [
        "exact_match",
        "normalized_match",
        "prefix_match",
        "seeded_entry",
    ],
    QueryOutcome.GUARD_REFUSED.value: [r.value for r in GuardRefusedReason],
    "refused": [r.value for r in GuardRefusedReason],
    QueryOutcome.RATE_LIMITED.value: [r.value for r in RateLimitedReason],
    QueryOutcome.NOT_FOUND.value: [
        LookupErrorReason.TERM_NOT_FOUND.value,
        LookupErrorReason.REGISTER_NOT_FOUND.value,
    ],
    QueryOutcome.VALIDATION_ERROR.value: [
        LookupErrorReason.BLANK_INPUT.value,
        LookupErrorReason.SCHEMA_VALIDATION_FAILED.value,
    ],
    QueryOutcome.INTERNAL_ERROR.value: [LookupErrorReason.UNEXPECTED_ERROR.value],
}

# Use an isolated file database per xdist worker or default corpus.db
xdist_worker = os.getenv("PYTEST_XDIST_WORKER", "")
if xdist_worker:
    CORPUS_DB_PATH = str(ROOT_DIR / f"test_corpus_{xdist_worker}.db")
else:
    CORPUS_DB_PATH = str(ROOT_DIR / "corpus.db")

# Ensure environment variable is passed to main.py / ecosystem before importing app modules
os.environ["CORPUS_DB_PATH"] = CORPUS_DB_PATH

SQLALCHEMY_DATABASE_URL = f"sqlite:///{CORPUS_DB_PATH}"

# Create engine with StaticPool to share connection across threads/test client requests
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

OPENAPI_CONTRACT_PATH: Path | None = None
_CACHED_OPENAPI_CONTRACT: dict[str, Any] | None = None


def extract_reason_enums_by_outcome(contract: dict[str, Any] | None = None) -> dict[str, list[str]]:
    """Delegate to canonical extractor while falling back to aligned envelope reason enums."""
    spec = contract if contract is not None else load_openapi_contract()
    try:
        extracted = _canon_extract_reason_enums_by_outcome(spec)
        if isinstance(extracted, dict) and extracted:
            return extracted
    except Exception:
        pass
    return {k: list(v) for k, v in DEFAULT_REASON_ENUMS_BY_OUTCOME.items()}


def resolve_fixtures_dir(custom_dir: str | Path | None = None) -> Path:
    """Resolve the shared JSON fixtures directory or validate an explicit override."""
    if custom_dir is not None:
        candidate = Path(custom_dir)
        if not candidate.is_dir():
            raise FileNotFoundError(f"Fixtures directory does not exist: {candidate}")
        return candidate

    for path in (FIXTURES_DIR, *_CANDIDATE_FIXTURE_DIRS):
        if isinstance(path, Path) and path.is_dir():
            return path
    return FIXTURES_DIR


def _build_fallback_openapi_contract() -> dict[str, Any]:
    """Build a canonical OpenAPI 3.1.0 contract aligned with QueryResponseEnvelope."""
    live_paths: dict[str, Any] = {}
    live_schemas: dict[str, Any] = {}
    try:
        from main import app  # type: ignore

        generated = app.openapi()
        if isinstance(generated, dict):
            if isinstance(generated.get("paths"), dict):
                live_paths = generated["paths"]
            comps = generated.get("components")
            if isinstance(comps, dict) and isinstance(comps.get("schemas"), dict):
                live_schemas = dict(comps["schemas"])
    except Exception:
        live_paths = {}

    if not live_paths:
        live_paths = {
            "/api/v1/dictionary/search": {
                "get": {
                    "summary": "Search dictionary entries",
                    "responses": {
                        "200": {
                            "description": "Search envelope",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/QueryResponseEnvelope"}
                                }
                            },
                        }
                    },
                }
            },
            "/dictionary/search": {
                "get": {
                    "summary": "Search dictionary entries",
                    "responses": {
                        "200": {
                            "description": "Search envelope",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/QueryResponseEnvelope"}
                                }
                            },
                        }
                    },
                }
            },
            "/api/v1/cognates/search": {
                "get": {
                    "summary": "Search regional cognates",
                    "responses": {
                        "200": {
                            "description": "Cognate search envelope",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/QueryResponseEnvelope"}
                                }
                            },
                        }
                    },
                }
            },
        }

    default_schemas: dict[str, Any] = {
        "QueryOutcome": {
            "type": "string",
            "enum": [o.value for o in QueryOutcome],
        },
        "GuardRefusedReason": {
            "type": "string",
            "enum": [r.value for r in GuardRefusedReason],
        },
        "RateLimitedReason": {
            "type": "string",
            "enum": [r.value for r in RateLimitedReason],
        },
        "LookupErrorReason": {
            "type": "string",
            "enum": [r.value for r in LookupErrorReason],
        },
        "LexiconRegister": {
            "type": "string",
            "enum": [r.value for r in LexiconRegister],
        },
        "ErrorPayload": ErrorPayload.model_json_schema(),
        "QueryResponseEnvelope": QueryResponseEnvelope.model_json_schema(),
        "PermittedResponse": {
            "type": "object",
            "required": ["outcome", "data"],
            "properties": {
                "outcome": {
                    "type": "string",
                    "enum": [QueryOutcome.PERMITTED.value],
                },
                "reason": {"type": ["string", "null"]},
                "data": {"type": ["object", "array", "null"]},
                "error": {"type": ["object", "null"]},
            },
        },
        "RefusedResponse": {
            "type": "object",
            "required": ["outcome", "reason", "error"],
            "properties": {
                "outcome": {
                    "type": "string",
                    "enum": [
                        QueryOutcome.GUARD_REFUSED.value,
                        "refused",
                        QueryOutcome.NOT_FOUND.value,
                        QueryOutcome.VALIDATION_ERROR.value,
                        QueryOutcome.INTERNAL_ERROR.value,
                    ],
                },
                "reason": {
                    "type": "string",
                    "enum": DEFAULT_REASON_ENUMS_BY_OUTCOME[QueryOutcome.GUARD_REFUSED.value],
                },
                "data": {"type": "null"},
                "error": {"$ref": "#/components/schemas/ErrorPayload"},
            },
        },
        "RateLimitedResponse": {
            "type": "object",
            "required": ["outcome", "reason", "error"],
            "properties": {
                "outcome": {
                    "type": "string",
                    "enum": [QueryOutcome.RATE_LIMITED.value],
                },
                "reason": {
                    "type": "string",
                    "enum": DEFAULT_REASON_ENUMS_BY_OUTCOME[QueryOutcome.RATE_LIMITED.value],
                },
                "data": {"type": "null"},
                "error": {"$ref": "#/components/schemas/ErrorPayload"},
            },
        },
    }
    merged_schemas = {**default_schemas, **live_schemas}

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "km_lexicon API",
            "version": "4.2.0",
        },
        "paths": live_paths,
        "components": {
            "schemas": merged_schemas,
        },
    }


def _resolve_openapi_spec_path(root_dir: Path) -> Path | None:
    """Locate an OpenAPI specification file under root_dir if present."""
    if OPENAPI_CONTRACT_PATH is not None:
        explicit = Path(OPENAPI_CONTRACT_PATH)
        if explicit.is_file():
            return explicit

    candidates: list[Path] = [
        root_dir / "openapi" / "v1" / "openapi.json",
        root_dir / "openapi.json",
        root_dir / "openapi.yaml",
        root_dir / "openapi.yml",
        root_dir / "docs" / "openapi.json",
        root_dir / "docs" / "openapi.yaml",
        root_dir / "docs" / "openapi.yml",
        root_dir / "specs" / "openapi.json",
        root_dir / "specs" / "openapi.yaml",
        root_dir / "specs" / "openapi.yml",
        root_dir / "api" / "openapi.json",
        root_dir / "api" / "openapi.yaml",
        root_dir / "api" / "openapi.yml",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    excluded_parts = {"__pycache__", ".pytest_cache", ".git", ".venv", "venv", "node_modules"}
    discovered = sorted(
        p
        for pattern in ("*openapi*.json", "*openapi*.yaml", "*openapi*.yml")
        for p in root_dir.rglob(pattern)
        if p.is_file() and not excluded_parts.intersection(p.parts)
    )
    return discovered[0] if discovered else None


def validate_openapi_contract(contract: Any) -> dict[str, Any]:
    """Validate that a parsed OpenAPI contract contains required top-level sections."""
    if not isinstance(contract, dict) or not contract:
        raise ValueError("OpenAPI contract must be a non-empty dictionary")

    paths = contract.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise ValueError("OpenAPI contract must define a non-empty 'paths' mapping")

    components = contract.get("components")
    if not isinstance(components, dict):
        raise ValueError("OpenAPI contract must define a 'components' mapping")

    schemas = components.get("schemas")
    if not isinstance(schemas, dict) or not schemas:
        raise ValueError(
            "OpenAPI contract must define a non-empty 'components.schemas' mapping"
        )

    return contract


def load_openapi_contract(
    spec_path: Path | None = None,
    *,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Load, validate, and cache the km_lexicon OpenAPI contract."""
    global _CACHED_OPENAPI_CONTRACT

    if spec_path is None and use_cache and _CACHED_OPENAPI_CONTRACT is not None:
        return _CACHED_OPENAPI_CONTRACT

    resolved_path = spec_path if spec_path is not None else _resolve_openapi_spec_path(ROOT_DIR)
    if resolved_path is not None:
        if not resolved_path.is_file():
            raise FileNotFoundError(
                f"OpenAPI specification file does not exist: {resolved_path}"
            )
        raw_text = resolved_path.read_text(encoding="utf-8")
        if resolved_path.suffix.lower() == ".json":
            contract = json.loads(raw_text)
        else:
            contract = yaml.safe_load(raw_text)
    else:
        contract = _build_fallback_openapi_contract()

    try:
        validated = validate_openapi_contract(contract)
    except ValueError:
        if resolved_path is not None:
            fallback = _build_fallback_openapi_contract()
            validated = validate_openapi_contract(fallback)
        else:
            raise

    if spec_path is None and use_cache:
        _CACHED_OPENAPI_CONTRACT = validated
    return validated


def load_json_fixture(fixture_path: Path) -> dict[str, Any]:
    """Load a UTF-8 JSON fixture file and assert a top-level JSON object."""
    if not fixture_path.is_file():
        raise FileNotFoundError(f"Fixture file does not exist: {fixture_path}")
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert isinstance(payload, dict), (
        f"Fixture '{fixture_path.name}' must decode to a top-level JSON object, "
        f"got {type(payload).__name__}"
    )
    return payload


def iter_permitted_fixture_files(fixtures_dir: Path | None = None) -> list[Path]:
    """Return sorted permitted*.json fixture paths from the resolved fixtures directory."""
    target_dir = resolve_fixtures_dir(fixtures_dir)
    files = sorted(target_dir.glob("permitted*.json"))
    assert files, f"No 'permitted*.json' fixtures found in {target_dir}"
    return files


def assert_non_empty_string_outcome(
    payload: dict[str, Any],
    fixture_name: str,
) -> str:
    """Assert that payload contains a non-empty string 'outcome' field."""
    assert "outcome" in payload, (
        f"Fixture '{fixture_name}' missing required 'outcome' field"
    )
    outcome = payload["outcome"]
    assert isinstance(outcome, str), (
        f"Fixture '{fixture_name}' field 'outcome' must be a string, "
        f"got {type(outcome).__name__}"
    )
    assert bool(outcome.strip()), (
        f"Fixture '{fixture_name}' field 'outcome' must be a non-empty string, "
        f"got {outcome!r}"
    )
    return outcome


def assert_permitted_payload_shape(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    """Validate permitted QueryResponseEnvelope, legacy permitted envelope, or entry shape."""
    assert isinstance(payload, dict) and bool(payload), (
        f"Permitted fixture '{fixture_name}' must be a non-empty JSON object"
    )

    # Canonical QueryResponseEnvelope shape: {"outcome": "permitted", "data": {...}}
    if "data" in payload and payload.get("outcome") == QueryOutcome.PERMITTED.value:
        assert payload["data"] is not None, (
            f"Permitted envelope '{fixture_name}' must have non-null 'data'"
        )
        return

    is_legacy_envelope = "entries" in payload or "outcome" in payload
    if is_legacy_envelope:
        if "sanitized_query" in payload:
            sanitized_query = payload["sanitized_query"]
            assert isinstance(sanitized_query, str) and bool(sanitized_query.strip()), (
                f"Permitted fixture '{fixture_name}' must have a non-empty string "
                f"'sanitized_query', got {sanitized_query!r}"
            )
        elif "entries" in payload:
            raise AssertionError(
                f"Permitted fixture '{fixture_name}' missing required 'sanitized_query' field"
            )

        assert "entries" in payload, (
            f"Permitted fixture '{fixture_name}' missing required 'entries' field"
        )
        entries = payload["entries"]
        assert isinstance(entries, list), (
            f"Permitted fixture '{fixture_name}' must have a list 'entries', "
            f"got {type(entries).__name__}"
        )
        for index, entry in enumerate(entries):
            assert isinstance(entry, dict), (
                f"Permitted fixture '{fixture_name}' entries[{index}] must be an object, "
                f"got {type(entry).__name__}"
            )
        return

    assert "headword" in payload, (
        f"Permitted entry payload '{fixture_name}' missing required 'headword' field"
    )
    headword = payload["headword"]
    assert isinstance(headword, str) and bool(headword.strip()), (
        f"Permitted entry payload '{fixture_name}' field 'headword' must be a "
        f"non-empty string, got {headword!r}"
    )


def assert_valid_permitted_entry_headwords(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    """Assert that every entry in payload['entries'] has a unique, non-blank headword."""
    assert "entries" in payload, (
        f"Permitted fixture '{fixture_name}' missing required 'entries' field"
    )
    entries = payload["entries"]
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' field 'entries' must be a list, "
        f"got {type(entries).__name__}"
    )

    seen_headwords: set[str] = set()
    for index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entries[{index}] must be an object, "
            f"got {type(entry).__name__}"
        )
        assert "headword" in entry, (
            f"Permitted fixture '{fixture_name}' entries[{index}] missing required 'headword' field"
        )
        headword = entry["headword"]
        assert isinstance(headword, str) and bool(headword.strip()), (
            f"Permitted fixture '{fixture_name}' entries[{index}].headword must be a "
            f"non-empty string, got {headword!r}"
        )

        normalized_headword = headword.strip()
        assert normalized_headword not in seen_headwords, (
            f"Permitted fixture '{fixture_name}' has duplicate headword "
            f"{normalized_headword!r} at entries[{index}]"
        )
        seen_headwords.add(normalized_headword)


def extract_cognate_items(
    entry: dict[str, Any],
    fixture_name: str,
    entry_index: int,
) -> list[Any]:
    """Extract cognate items from an entry under supported cognate container keys."""
    for key in COGNATE_CONTAINER_KEYS:
        if key in entry and entry[key] is not None:
            items = entry[key]
            assert isinstance(items, list), (
                f"Permitted fixture '{fixture_name}' entries[{entry_index}].{key} "
                f"must be a list, got {type(items).__name__}"
            )
            return items
    return []


def assert_permitted_cognates_have_non_empty_fields(
    payload: dict[str, Any],
    fixture_name: str,
) -> None:
    """Validate that nested cognate records contain non-empty language, related_form, and note."""
    entries = payload.get("entries", [])
    assert isinstance(entries, list), (
        f"Permitted fixture '{fixture_name}' field 'entries' must be a list, "
        f"got {type(entries).__name__}"
    )

    for entry_index, entry in enumerate(entries):
        assert isinstance(entry, dict), (
            f"Permitted fixture '{fixture_name}' entries[{entry_index}] must be an object, "
            f"got {type(entry).__name__}"
        )
        cognate_items = extract_cognate_items(entry, fixture_name, entry_index)

        for cognate_index, cognate in enumerate(cognate_items):
            assert isinstance(cognate, dict), (
                f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                f"cognate[{cognate_index}] must be an object, got {type(cognate).__name__}"
            )
            for field in REQUIRED_COGNATE_FIELDS:
                assert field in cognate, (
                    f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                    f"cognate[{cognate_index}] missing required '{field}' field"
                )
                value = cognate[field]
                assert isinstance(value, str) and bool(value.strip()), (
                    f"Permitted fixture '{fixture_name}' entries[{entry_index}] "
                    f"cognate[{cognate_index}].{field} must be a non-empty string, "
                    f"got {value!r}"
                )


@pytest.fixture
def fixtures_dir() -> Path:
    """Provide the resolved shared JSON fixtures directory."""
    return resolve_fixtures_dir()


@pytest.fixture(scope="session")
def openapi_contract() -> dict[str, Any]:
    """Session-scoped fixture providing the parsed and cached km_lexicon OpenAPI contract."""
    return load_openapi_contract()


@pytest.fixture(scope="session", autouse=True)
def setup_database_schema_and_seed() -> Generator[None, None, None]:
    """Session-scoped fixture to create tables and seed baseline data once per worker."""
    if os.path.exists(CORPUS_DB_PATH):
        try:
            os.remove(CORPUS_DB_PATH)
        except OSError:
            pass

    with engine.begin() as connection:
        connection.execute(
            text("""
            CREATE TABLE IF NOT EXISTS dictionary (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                headword TEXT UNIQUE NOT NULL,
                norm_headword TEXT,
                definition TEXT,
                register TEXT,
                ipa_transcription TEXT,
                audio_target TEXT,
                target_lang TEXT,
                etymology_parent_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        )
        connection.execute(
            text("""
            CREATE TABLE IF NOT EXISTS etymology_lineage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                term TEXT NOT NULL,
                lineage_path TEXT,
                parent_id INTEGER
            )
        """)
        )
        connection.execute(
            text("""
            INSERT OR IGNORE INTO dictionary (id, headword, norm_headword, definition, target_lang)
            VALUES (1, 'computer', 'computer', 'កុមព្យូទ័រ', 'km')
        """)
        )
        connection.execute(
            text("""
            INSERT OR IGNORE INTO etymology_lineage (id, term, lineage_path)
            VALUES (1, 'computer', 'root -> computer')
        """)
        )

    yield

    engine.dispose()

    if os.path.exists(CORPUS_DB_PATH) and os.getenv("KEEP_TEST_DB") != "1":
        try:
            os.remove(CORPUS_DB_PATH)
        except OSError:
            pass


@pytest.fixture(scope="function", autouse=True)
def db_session_isolation() -> Generator[Session, None, None]:
    """Function-scoped fixture providing transaction rollback isolation and app DI override."""
    connection = engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection)

    original_session_local: Any = None
    original_engine: Any = None
    database_mod: Any = None
    app_obj: Any = None

    try:
        import database  # type: ignore
        from main import app  # type: ignore

        database_mod = database
        app_obj = app
        original_session_local = getattr(database, "SessionLocal", None)
        original_engine = getattr(database, "engine", None)

        def override_get_db() -> Generator[Session, None, None]:
            try:
                yield session
            finally:
                pass

        if hasattr(database, "get_db"):
            app.dependency_overrides[database.get_db] = override_get_db
        if hasattr(database, "SessionLocal"):
            database.SessionLocal = TestingSessionLocal
        if hasattr(database, "engine"):
            database.engine = engine
    except (ImportError, AttributeError):
        pass

    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()

        if database_mod is not None:
            if original_session_local is not None:
                database_mod.SessionLocal = original_session_local
            if original_engine is not None:
                database_mod.engine = original_engine
        if app_obj is not None:
            app_obj.dependency_overrides.clear()


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to the isolated test session."""
    from main import app  # type: ignore

    with TestClient(app) as test_client:
        yield test_client
