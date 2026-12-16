from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT_DIR / ".env" if (ROOT_DIR / ".env").exists() else Path.cwd() / ".env"
DEFAULT_COLLECTION = os.getenv("TYPESENSE_INDEX_COLLECTION", "omnisense_lexicon")


def _load_root_dotenv(env_path: Path) -> dict[str, str]:
    """Parse key=value pairs from the km_lexicon root .env file."""
    loaded: dict[str, str] = {}
    if not env_path.is_file():
        return loaded

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().rstrip("\r")
        if len(val) >= 2 and (
            (val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")
        ):
            val = val[1:-1]
        loaded[key] = val
    return loaded


def _resolve_typesense_config() -> tuple[str, str, float]:
    """Resolve Typesense base URL, API key from env/root .env, and timeout."""
    dotenv_vars = _load_root_dotenv(ENV_FILE)

    api_key = (
        (os.getenv("TYPESENSE_API_KEY") or dotenv_vars.get("TYPESENSE_API_KEY") or "")
        .strip()
        .rstrip("\r")
    )

    raw_url = (
        (os.getenv("TYPESENSE_URL") or dotenv_vars.get("TYPESENSE_URL") or "")
        .strip()
        .rstrip("/")
    )

    if not raw_url:
        protocol = (
            os.getenv("TYPESENSE_PROTOCOL")
            or dotenv_vars.get("TYPESENSE_PROTOCOL")
            or "http"
        ).strip()
        host = (
            os.getenv("TYPESENSE_HOST")
            or dotenv_vars.get("TYPESENSE_HOST")
            or "127.0.0.1"
        ).strip()
        port = (
            os.getenv("TYPESENSE_PORT") or dotenv_vars.get("TYPESENSE_PORT") or "8108"
        ).strip()
        raw_url = f"{protocol}://{host}:{port}"

    timeout_raw = (
        os.getenv("TYPESENSE_TIMEOUT") or dotenv_vars.get("TYPESENSE_TIMEOUT") or "5.0"
    ).strip()
    try:
        timeout = max(0.5, float(timeout_raw))
    except ValueError:
        timeout = 5.0

    return raw_url, api_key, timeout


def _default_sort_index(
    collection_schema: dict[str, Any] | None = None,
    fallback: int = 999_999_999,
) -> int:
    """Resolve a safe integer value for the collection's default_sorting_field."""
    if isinstance(collection_schema, dict):
        sort_field = collection_schema.get("default_sorting_field")
        if isinstance(sort_field, str) and sort_field:
            for field in collection_schema.get("fields", []):
                if isinstance(field, dict) and field.get("name") == sort_field:
                    if field.get("type") == "int64":
                        return 9_999_999_999
                    return fallback
    return fallback


def build_sample_lexicon_doc(
    doc_id: str = "km_computer_01",
    *,
    sort_index: int = 999_999_999,
    collection_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a structured Khmer lexicon indexing payload compatible with omnisense_lexicon."""
    resolved_sort_index = (
        _default_sort_index(collection_schema) if collection_schema else sort_index
    )
    return {
        "id": doc_id,
        "headword": "កុមព្យូទ័រ",
        "norm_headword": "កុមព្យូទ័រ",
        "canonical_headword": "កុំព្យូទ័រ",
        "canonical_form": "កុមព្យូទ័រ",
        "pos": "ន.",
        "definition": "ម៉ាស៊ីនគណនាអេឡិចត្រូនិក (កំណត់តេស្តសម្រាប់ការធ្វើលិបិក្រម)",
        "source_title": "វចនានុក្រមជួនណាត",
        "sort_index": resolved_sort_index,
        "orthographic_variants": {
            "standard_nckl": "កុំព្យូទ័រ",
            "variant_forms": ["កុមព្យូទ័រ", "កុំព្យុទ័រ"],
        },
        "root_origin_taxonomy": [
            {
                "source_language": "English",
                "etymon": "computer",
                "notes": (
                    "Adopted in early modern era; adapted with 'កុម-' prefix to avoid "
                    "confusion with negative particle 'កុំ'."
                ),
            }
        ],
        "cross_linguistic_cognates": [
            {"language": "Thai", "cognate": "คอมพิวเตอร์"},
        ],
    }


@pytest.fixture(scope="module")
def typesense_context() -> dict[str, Any]:
    """Provide a reusable requests.Session and Typesense config loaded from env/root .env."""
    base_url, api_key, timeout = _resolve_typesense_config()
    if not api_key:
        pytest.skip(f"TYPESENSE_API_KEY not found in {ENV_FILE} or environment")

    session = requests.Session()
    session.headers.update(
        {
            "X-TYPESENSE-API-KEY": api_key,
            "Content-Type": "application/json",
        }
    )

    try:
        health = session.get(f"{base_url}/health", timeout=timeout)
    except requests.RequestException as exc:
        session.close()
        pytest.skip(f"Typesense unreachable at {base_url}: {exc}")

    if health.status_code != 200:
        session.close()
        pytest.skip(
            f"Typesense /health returned HTTP {health.status_code} at {base_url}"
        )

    try:
        yield {
            "base_url": base_url,
            "api_key": api_key,
            "timeout": timeout,
            "session": session,
        }
    finally:
        session.close()


def test_root_dotenv_api_key_loaded() -> None:
    """Verify root .env or environment provides a non-empty TYPESENSE_API_KEY."""
    base_url, api_key, _ = _resolve_typesense_config()
    assert base_url.startswith(("http://", "https://"))
    assert api_key, f"Expected non-empty TYPESENSE_API_KEY in {ENV_FILE} or environment"


def test_sample_lexicon_document_structure() -> None:
    """Validate required fields and Khmer/cognate structure before indexing."""
    doc = build_sample_lexicon_doc()
    assert doc["id"] == "km_computer_01"
    assert isinstance(doc["sort_index"], int)
    assert doc["headword"] == "កុមព្យូទ័រ"
    assert doc["canonical_form"]
    assert (
        "កុំព្យូទ័រ" in doc["orthographic_variants"]["variant_forms"]
        or doc["orthographic_variants"]["standard_nckl"]
    )
    assert doc["root_origin_taxonomy"][0]["source_language"] == "English"
    assert doc["cross_linguistic_cognates"][0]["language"] == "Thai"


def test_typesense_collection_and_document_upsert_roundtrip(
    typesense_context: dict[str, Any],
) -> None:
    """Verify target collection exists and round-trip upsert/retrieve/cleanup cleanly."""
    session: requests.Session = typesense_context["session"]
    base_url: str = typesense_context["base_url"]
    timeout: float = typesense_context["timeout"]

    col_resp = session.get(
        f"{base_url}/collections/{DEFAULT_COLLECTION}", timeout=timeout
    )
    if col_resp.status_code == 404:
        pytest.skip(f"Typesense collection '{DEFAULT_COLLECTION}' does not exist yet")
    assert col_resp.status_code == 200, (
        f"Unexpected collection status: {col_resp.status_code} {col_resp.text}"
    )

    collection_schema = col_resp.json()
    doc_id = f"test_index_{DEFAULT_COLLECTION}_km_computer_01"
    payload = build_sample_lexicon_doc(
        doc_id=doc_id,
        collection_schema=collection_schema,
    )

    try:
        upsert_resp = session.post(
            f"{base_url}/collections/{DEFAULT_COLLECTION}/documents",
            params={"action": "upsert"},
            json=payload,
            timeout=timeout,
        )
        assert upsert_resp.status_code in (200, 201), (
            f"Document upsert failed ({upsert_resp.status_code}): {upsert_resp.text}"
        )

        get_resp = session.get(
            f"{base_url}/collections/{DEFAULT_COLLECTION}/documents/{doc_id}",
            timeout=timeout,
        )
        assert get_resp.status_code == 200, (
            f"Document retrieve failed ({get_resp.status_code}): {get_resp.text}"
        )
        retrieved = get_resp.json()
        assert retrieved.get("id") == doc_id
        assert retrieved.get("sort_index") == payload["sort_index"]
    finally:
        session.delete(
            f"{base_url}/collections/{DEFAULT_COLLECTION}/documents/{doc_id}",
            timeout=timeout,
        )
