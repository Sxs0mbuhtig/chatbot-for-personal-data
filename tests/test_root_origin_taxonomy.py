#!/usr/bin/env python3
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
import requests

ROOT_DIR = Path(__file__).resolve().parent.parent


def _resolve_root_env_file() -> Path:
    """Locate the .env file at the km_lexicon root."""
    candidates = [
        ROOT_DIR / ".env",
        Path("/home/sam_workstation/km_lexicon/.env"),
        Path.cwd() / ".env",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


ENV_FILE = _resolve_root_env_file()
DEFAULT_COLLECTION = (
    os.getenv("TYPESENSE_TAXONOMY_COLLECTION")
    or os.getenv("TYPESENSE_INDEX_COLLECTION")
    or "omnisense_lexicon"
)


def _read_root_dotenv(env_path: Path) -> dict[str, str]:
    """Read key=value entries from the km_lexicon root .env file."""
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values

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
        values[key] = val
    return values


def _load_typesense_settings() -> tuple[str, str, float]:
    """Load Typesense URL, API key strictly from root .env/env, and request timeout."""
    env_data = _read_root_dotenv(ENV_FILE)

    api_key = (
        (env_data.get("TYPESENSE_API_KEY") or os.getenv("TYPESENSE_API_KEY") or "")
        .strip()
        .rstrip("\r")
    )

    base_url = (
        (env_data.get("TYPESENSE_URL") or os.getenv("TYPESENSE_URL") or "")
        .strip()
        .rstrip("/")
    )

    if not base_url:
        protocol = (
            env_data.get("TYPESENSE_PROTOCOL")
            or os.getenv("TYPESENSE_PROTOCOL")
            or "http"
        ).strip()
        host = (
            env_data.get("TYPESENSE_HOST") or os.getenv("TYPESENSE_HOST") or "127.0.0.1"
        ).strip()
        port = (
            env_data.get("TYPESENSE_PORT") or os.getenv("TYPESENSE_PORT") or "8108"
        ).strip()
        base_url = f"{protocol}://{host}:{port}"

    timeout_str = (
        env_data.get("TYPESENSE_TIMEOUT") or os.getenv("TYPESENSE_TIMEOUT") or "5.0"
    ).strip()
    try:
        timeout = max(0.5, float(timeout_str))
    except ValueError:
        timeout = 5.0

    return base_url, api_key, timeout


def build_root_origin_metadata() -> dict[str, Any]:
    """Build structured Khmer root-origin taxonomy, variant, and cognate metadata."""
    return {
        "canonical_form": "កុមព្យូទ័រ",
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


def _default_value_for_field(
    field_def: dict[str, Any], canonical: str, doc_id: str
) -> Any:
    """Provide a schema-valid fallback value for non-optional Typesense fields."""
    name = field_def.get("name", "")
    ftype = field_def.get("type", "string")

    if name == "id":
        return doc_id
    if name in ("headword", "norm_headword", "canonical_form"):
        return canonical
    if name == "pos":
        return "ន."
    if name == "definition":
        return "កុមព្យូទ័រ / កុំព្យូទ័រ (English: computer; Thai: คอมพิวเตอร์)"
    if name in ("source_title", "source"):
        return "Chuon Nath"
    if name == "sort_index":
        return 0

    if ftype.endswith("[]"):
        return []
    if ftype.startswith("int") or ftype == "float":
        return 0
    if ftype == "bool":
        return False
    return ""


def build_typesense_doc(
    doc_id: str = "km_computer_01",
    schema_fields: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a Typesense document payload aligned with the target collection schema."""
    meta = build_root_origin_metadata()
    canonical = meta["canonical_form"]
    taxonomy_item = meta["root_origin_taxonomy"][0]
    cognate_item = meta["cross_linguistic_cognates"][0]

    candidate: dict[str, Any] = {
        "id": doc_id,
        "headword": canonical,
        "norm_headword": canonical,
        "canonical_form": canonical,
        "pos": "ន.",
        "definition": "កុមព្យូទ័រ / កុំព្យូទ័រ (English: computer; Thai: คอมพิวเตอร์)",
        "source_title": "Chuon Nath",
        "source": "Chuon Nath",
        "orthographic_variants": meta["orthographic_variants"],
        "root_origin_taxonomy": meta["root_origin_taxonomy"],
        "cross_linguistic_cognates": meta["cross_linguistic_cognates"],
        "source_language": taxonomy_item["source_language"],
        "etymon": taxonomy_item["etymon"],
        "cognate_th": cognate_item["cognate"],
        "sort_index": 0,
    }

    if not schema_fields:
        return candidate

    payload: dict[str, Any] = {}
    for field_def in schema_fields:
        if not isinstance(field_def, dict):
            continue
        fname = field_def.get("name")
        if not fname:
            continue
        is_optional = bool(field_def.get("optional", False))
        if fname in candidate:
            val = candidate[fname]
            if val is not None or is_optional:
                payload[fname] = val
            else:
                payload[fname] = _default_value_for_field(field_def, canonical, doc_id)
        elif not is_optional:
            payload[fname] = _default_value_for_field(field_def, canonical, doc_id)

    payload["id"] = doc_id
    return payload


@pytest.fixture(scope="module")
def typesense_session_context() -> dict[str, Any]:
    """Create a pooled requests.Session authenticated from root .env."""
    base_url, api_key, timeout = _load_typesense_settings()
    if not api_key:
        pytest.skip(f"TYPESENSE_API_KEY missing in {ENV_FILE} and environment")

    session = requests.Session()
    session.headers.update(
        {
            "X-TYPESENSE-API-KEY": api_key,
            "Content-Type": "application/json",
        }
    )

    try:
        health_resp = session.get(f"{base_url}/health", timeout=timeout)
    except requests.RequestException as exc:
        session.close()
        pytest.skip(f"Typesense unreachable at {base_url}: {exc}")

    if health_resp.status_code != 200:
        session.close()
        pytest.skip(
            f"Typesense /health returned HTTP {health_resp.status_code} at {base_url}"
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


def test_root_dotenv_provides_typesense_key() -> None:
    """Ensure root .env configuration is present and supplies TYPESENSE_API_KEY."""
    base_url, api_key, _ = _load_typesense_settings()
    assert base_url.startswith(("http://", "https://"))
    assert api_key, f"TYPESENSE_API_KEY must be set in {ENV_FILE}"


def test_root_origin_taxonomy_payload_shape() -> None:
    """Validate etymology taxonomy, orthographic variants, and cognate fields."""
    meta = build_root_origin_metadata()
    taxonomy = meta["root_origin_taxonomy"]
    assert isinstance(taxonomy, list) and len(taxonomy) == 1
    assert taxonomy[0]["source_language"] == "English"
    assert taxonomy[0]["etymon"] == "computer"
    assert "កុម-" in taxonomy[0]["notes"]
    assert meta["orthographic_variants"]["standard_nckl"] == "កុំព្យូទ័រ"
    assert meta["cross_linguistic_cognates"][0]["cognate"] == "คอมพิวเตอร์"


def test_root_origin_taxonomy_typesense_roundtrip(
    typesense_session_context: dict[str, Any],
) -> None:
    """Upsert, fetch, and clean up a root-origin taxonomy document in omnisense_lexicon."""
    session: requests.Session = typesense_session_context["session"]
    base_url: str = typesense_session_context["base_url"]
    timeout: float = typesense_session_context["timeout"]

    col_resp = session.get(
        f"{base_url}/collections/{DEFAULT_COLLECTION}", timeout=timeout
    )
    if col_resp.status_code == 404:
        pytest.skip(f"Typesense collection '{DEFAULT_COLLECTION}' not found")
    assert col_resp.status_code == 200, (
        f"Unexpected response checking collection '{DEFAULT_COLLECTION}': "
        f"{col_resp.status_code} {col_resp.text}"
    )

    col_data = col_resp.json()
    schema_fields = [
        f for f in col_data.get("fields", []) if isinstance(f, dict) and f.get("name")
    ]

    doc_id = f"test_taxonomy_{DEFAULT_COLLECTION}_km_computer_01"
    payload = build_typesense_doc(doc_id=doc_id, schema_fields=schema_fields)

    try:
        post_resp = session.post(
            f"{base_url}/collections/{DEFAULT_COLLECTION}/documents",
            params={"action": "upsert"},
            json=payload,
            timeout=timeout,
        )
        assert post_resp.status_code in (200, 201), (
            f"Taxonomy document upsert failed ({post_resp.status_code}): {post_resp.text}"
        )

        get_resp = session.get(
            f"{base_url}/collections/{DEFAULT_COLLECTION}/documents/{doc_id}",
            timeout=timeout,
        )
        assert get_resp.status_code == 200, (
            f"Taxonomy document fetch failed ({get_resp.status_code}): {get_resp.text}"
        )
        fetched = get_resp.json()
        assert fetched.get("id") == doc_id
    finally:
        session.delete(
            f"{base_url}/collections/{DEFAULT_COLLECTION}/documents/{doc_id}",
            timeout=timeout,
        )
