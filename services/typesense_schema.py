from __future__ import annotations

import argparse
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import typesense


def _resolve_repo_root() -> Path:
    """Locate the km_lexicon repository root."""
    here = Path(__file__).resolve()
    candidates = [
        here.parent,
        here.parent.parent,
        Path("/home/sam_workstation/km_lexicon"),
    ]
    for candidate in candidates:
        if (
            (candidate / ".env").is_file()
            or (candidate / "docker-compose.yml").is_file()
            or (candidate / "pyproject.toml").is_file()
        ):
            return candidate
    return here.parent


ROOT_DIR = _resolve_repo_root()
ENV_FILE = ROOT_DIR / ".env"


def _load_root_dotenv(env_path: Path) -> dict[str, str]:
    """Parse key=value entries from the km_lexicon root .env file."""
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


def _resolve_typesense_config(
    dotenv_values: dict[str, str],
) -> tuple[str, str, int, str, float]:
    """Resolve protocol, host, port, API key, and timeout from root .env / env."""
    api_key = (
        (dotenv_values.get("TYPESENSE_API_KEY") or os.getenv("TYPESENSE_API_KEY") or "")
        .strip()
        .rstrip("\r")
    )
    if not api_key:
        raise RuntimeError(
            f"TYPESENSE_API_KEY is missing or empty. Set it in {ENV_FILE}."
        )

    raw_url = (
        (dotenv_values.get("TYPESENSE_URL") or os.getenv("TYPESENSE_URL") or "")
        .strip()
        .rstrip("/")
    )

    if raw_url:
        parsed = urlparse(raw_url if "://" in raw_url else f"http://{raw_url}")
        protocol = (parsed.scheme or "http").strip()
        host = (parsed.hostname or "127.0.0.1").strip()
        default_port = 443 if protocol == "https" else 8108
        port = parsed.port or default_port
    else:
        protocol = (
            dotenv_values.get("TYPESENSE_PROTOCOL")
            or os.getenv("TYPESENSE_PROTOCOL")
            or "http"
        ).strip()
        host = (
            dotenv_values.get("TYPESENSE_HOST")
            or os.getenv("TYPESENSE_HOST")
            or "127.0.0.1"
        ).strip()
        port_raw = (
            dotenv_values.get("TYPESENSE_PORT") or os.getenv("TYPESENSE_PORT") or "8108"
        ).strip()
        try:
            port = int(port_raw)
        except ValueError:
            port = 8108

    timeout_raw = (
        dotenv_values.get("TYPESENSE_TIMEOUT") or os.getenv("TYPESENSE_TIMEOUT") or "10"
    ).strip()
    try:
        timeout = max(2.0, float(timeout_raw))
    except ValueError:
        timeout = 10.0

    return protocol, host, port, api_key, timeout


_DOTENV_VALUES = _load_root_dotenv(ENV_FILE)
TS_PROTOCOL, TS_HOST, TS_PORT, TS_API_KEY, TS_TIMEOUT = _resolve_typesense_config(
    _DOTENV_VALUES
)

client = typesense.Client(
    {
        "nodes": [{"host": TS_HOST, "port": TS_PORT, "protocol": TS_PROTOCOL}],
        "api_key": TS_API_KEY,
        "connection_timeout_seconds": TS_TIMEOUT,
    }
)

DEFAULT_COLLECTION_NAME = (
    _DOTENV_VALUES.get("TYPESENSE_SCHEMA_COLLECTION")
    or os.getenv("TYPESENSE_SCHEMA_COLLECTION")
    or "km_lexicon_entries"
)


def build_lexicon_schema(
    collection_name: str = DEFAULT_COLLECTION_NAME,
    vector_dim: int = 768,
) -> dict[str, Any]:
    """Build the Typesense collection schema with dual vector support and numeric sort field."""
    dim = max(1, int(vector_dim))
    return {
        "name": collection_name,
        "fields": [
            {"name": "id", "type": "string"},
            {
                "name": "canonical_headword",
                "type": "string",
                "facet": True,
                "infix": True,
            },
            {"name": "phonetic_ipa", "type": "string", "optional": True},
            # Facetable lists across all homonyms for filtering
            {
                "name": "pos_km_list",
                "type": "string[]",
                "facet": True,
                "optional": True,
            },
            {
                "name": "pos_en_list",
                "type": "string[]",
                "facet": True,
                "optional": True,
            },
            {
                "name": "etymology_origins",
                "type": "string[]",
                "facet": True,
                "optional": True,
            },
            {"name": "registers", "type": "string[]", "facet": True, "optional": True},
            {
                "name": "domain_categories",
                "type": "string[]",
                "facet": True,
                "optional": True,
            },
            # Concatenated definitions for keyword search
            {"name": "all_definitions_km", "type": "string", "optional": True},
            {"name": "all_definitions_en", "type": "string", "optional": True},
            # Dual-language Vector Embeddings
            {
                "name": "definition_km_vec",
                "type": "float[]",
                "num_dim": dim,
                "optional": True,
            },
            {
                "name": "definition_en_vec",
                "type": "float[]",
                "num_dim": dim,
                "optional": True,
            },
            # Raw nested JSON stored for rendering UI entry cards
            {
                "name": "homonyms_json",
                "type": "string",
                "index": False,
                "optional": True,
            },
            {"name": "sort_index", "type": "int32"},
        ],
        "default_sorting_field": "sort_index",
    }


lexicon_schema = build_lexicon_schema()


def reindex_schema(
    collection_name: str = DEFAULT_COLLECTION_NAME,
    vector_dim: int = 768,
    delete_existing: bool = True,
) -> dict[str, Any]:
    """Create or recreate the Typesense collection schema using root .env configuration."""
    start_ts = time.perf_counter()
    schema = build_lexicon_schema(
        collection_name=collection_name, vector_dim=vector_dim
    )

    if delete_existing:
        try:
            client.collections[collection_name].delete()
        except typesense.exceptions.ObjectNotFound:
            pass
        except (OSError, RuntimeError, ValueError) as exc:
            print(
                f"ℹ️ Existing collection delete skipped for '{collection_name}': {exc}"
            )

    created = client.collections.create(schema)
    elapsed_ms = (time.perf_counter() - start_ts) * 1000
    print(
        f"✓ Created '{collection_name}' Typesense collection "
        f"(vector_dim={vector_dim}) in {elapsed_ms:.1f} ms."
    )
    return created


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create or reindex Typesense lexicon schema."
    )
    parser.add_argument(
        "--collection",
        type=str,
        default=DEFAULT_COLLECTION_NAME,
        help=f"Target Typesense collection name (default: {DEFAULT_COLLECTION_NAME}).",
    )
    parser.add_argument(
        "--vector-dim",
        type=int,
        default=768,
        help="Embedding dimension for definition_km_vec and definition_en_vec (default: 768).",
    )
    parser.add_argument(
        "--no-delete",
        action="store_true",
        help="Do not delete an existing collection before creating.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    reindex_schema(
        collection_name=args.collection,
        vector_dim=args.vector_dim,
        delete_existing=not args.no_delete,
    )
