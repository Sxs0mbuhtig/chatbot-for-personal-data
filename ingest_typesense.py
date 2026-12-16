from __future__ import annotations

import argparse
import json
import os
import time
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import typesense
from dotenv import load_dotenv

from utils.formatting import clean_khmer as _canon_clean_khmer


def _resolve_repo_root() -> Path:
    """Resolve the km_lexicon repository root directory."""
    here = Path(__file__).resolve()
    candidates = [
        here.parent,
        here.parent.parent,
        Path("/home/sam_workstation/km_lexicon"),
    ]
    for candidate in candidates:
        if (
            (candidate / ".env").is_file()
            or (candidate / "schema.json").is_file()
            or (candidate / "docker-compose.yml").is_file()
        ):
            return candidate
    return here.parent


ROOT_DIR = _resolve_repo_root()
ENV_FILE = ROOT_DIR / ".env"

# Force loading .env from the km_lexicon root
load_dotenv(dotenv_path=ENV_FILE, override=True)


@lru_cache(maxsize=65536)
def clean_khmer(text: str, *args: Any, **kwargs: Any) -> str:
    """Cached Khmer text cleaner for high-throughput batch ingestion."""
    if not text:
        return ""
    return _canon_clean_khmer(text, *args, **kwargs)


def _resolve_typesense_config() -> tuple[str, str, int, str, float]:
    """Resolve protocol, host, port, API key, and timeout from root .env / env."""
    api_key = (os.getenv("TYPESENSE_API_KEY") or "").strip().rstrip("\r")
    if not api_key:
        raise RuntimeError(
            f"TYPESENSE_API_KEY is missing or empty. Configure it in {ENV_FILE}."
        )

    raw_url = (os.getenv("TYPESENSE_URL") or "").strip().rstrip("/")
    if raw_url:
        parsed = urlparse(raw_url if "://" in raw_url else f"http://{raw_url}")
        protocol = (parsed.scheme or "http").strip()
        host = (parsed.hostname or "127.0.0.1").strip()
        default_port = 443 if protocol == "https" else 8108
        port = parsed.port or default_port
    else:
        protocol = (os.getenv("TYPESENSE_PROTOCOL") or "http").strip()
        host = (os.getenv("TYPESENSE_HOST") or "127.0.0.1").strip()
        port_raw = (os.getenv("TYPESENSE_PORT") or "8108").strip()
        try:
            port = int(port_raw)
        except ValueError:
            port = 8108

    timeout_raw = (os.getenv("TYPESENSE_TIMEOUT") or "10").strip()
    try:
        timeout = max(1.0, float(timeout_raw))
    except ValueError:
        timeout = 10.0

    return protocol, host, port, api_key, timeout


def _build_client() -> typesense.Client:
    protocol, host, port, api_key, timeout = _resolve_typesense_config()
    return typesense.Client(
        {
            "nodes": [{"host": host, "port": port, "protocol": protocol}],
            "api_key": api_key,
            "connection_timeout_seconds": timeout,
        }
    )


def ensure_collection_schema(
    client: typesense.Client,
    schema: dict[str, Any],
    allow_recreate: bool = True,
) -> str:
    """Ensure the target Typesense collection exists and matches schema.json."""
    collection_name = str(schema["name"])
    required_fields = {
        f["name"]
        for f in schema.get("fields", [])
        if isinstance(f, dict) and f.get("name")
    }

    needs_recreation = False
    try:
        existing_collection = client.collections[collection_name].retrieve()
        existing_fields = {
            f["name"]
            for f in existing_collection.get("fields", [])
            if isinstance(f, dict) and f.get("name")
        }
        if existing_fields != required_fields:
            print(
                f"[Info] Schema field diff detected in '{collection_name}' "
                f"(missing={sorted(required_fields - existing_fields)}, extra={sorted(existing_fields - required_fields)})."
            )
            needs_recreation = allow_recreate
        else:
            print(f"[Info] Active collection '{collection_name}' matches schema.json.")
    except typesense.exceptions.ObjectNotFound:
        print(f"[Info] Collection '{collection_name}' not found. Creating...")
        needs_recreation = True
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"[Warning] Could not inspect collection '{collection_name}': {exc}")
        needs_recreation = allow_recreate

    if needs_recreation:
        try:
            client.collections[collection_name].delete()
        except (typesense.exceptions.ObjectNotFound, OSError, RuntimeError, ValueError):
            pass
        client.collections.create(schema)
        print(f"[Info] Collection '{collection_name}' created from schema.json.")

    return collection_name


def _format_entries(raw_data: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Transform raw Chuon Nath dictionary entries into Typesense documents."""
    documents: list[dict[str, Any]] = []
    source_title = "វចនានុក្រមជួន ណាត (ចេញផ្សាយគ្រឹះសករាជ ១៩៦៧)"

    for idx, entry in enumerate(raw_data, start=1):
        if not isinstance(entry, dict):
            continue
        hw = str(entry.get("t_main") or entry.get("headword") or "").strip()
        if not hw:
            continue

        defn = str(entry.get("t_exp") or entry.get("definition") or "").strip()
        pos = str(entry.get("t_pos") or entry.get("pos") or "").strip() or "ន."
        doc_id = str(entry.get("id") or idx)
        sort_idx = int(entry.get("sort_index", idx))

        documents.append(
            {
                "id": doc_id,
                "headword": hw,
                "norm_headword": clean_khmer(hw),
                "canonical_headword": str(
                    entry.get("canonical_headword") or hw
                ).strip(),
                "definition": defn,
                "pos": pos,
                "phonetic_ipa": str(entry.get("phonetic_ipa") or f"/{hw}/").strip(),
                "source_title": str(entry.get("source_title") or source_title).strip(),
                "sort_index": sort_idx,
            }
        )

    return documents


def main(
    batch_size: int = 2000,
    allow_recreate: bool = True,
    schema_path: Path | None = None,
    data_path: Path | None = None,
) -> int:
    """Ingest Chuon Nath lexicon entries into Typesense using root .env config."""
    start_ts = time.perf_counter()

    resolved_schema = schema_path or (ROOT_DIR / "schema.json")
    if not resolved_schema.is_file():
        raise FileNotFoundError(f"schema.json not found at {resolved_schema}")

    resolved_data = data_path or (ROOT_DIR / "chuon_nath_full.json")
    if not resolved_data.is_file():
        raise FileNotFoundError(f"chuon_nath_full.json not found at {resolved_data}")

    client = _build_client()
    schema = json.loads(resolved_schema.read_text(encoding="utf-8"))
    collection_name = ensure_collection_schema(
        client=client,
        schema=schema,
        allow_recreate=allow_recreate,
    )

    with resolved_data.open("r", encoding="utf-8") as f:
        raw_data = json.load(f)

    if not isinstance(raw_data, list):
        raise TypeError(
            f"Expected a JSON list in {resolved_data}, got {type(raw_data).__name__}"
        )

    documents = _format_entries(raw_data)
    safe_batch_size = max(1, int(batch_size))
    docs_api = client.collections[collection_name].documents

    for offset in range(0, len(documents), safe_batch_size):
        batch = documents[offset : offset + safe_batch_size]
        docs_api.import_(batch, {"action": "upsert", "batch_size": len(batch)})

    elapsed_s = time.perf_counter() - start_ts
    print(
        f"Successfully ingested {len(documents)} enterprise records into Typesense "
        f"collection '{collection_name}' in {elapsed_s:.2f}s (batch_size={safe_batch_size})."
    )
    return len(documents)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ingest Chuon Nath lexicon into Typesense."
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=2000,
        help="Batch size for Typesense document imports (default: 2000).",
    )
    parser.add_argument(
        "--no-recreate",
        action="store_true",
        help="Do not delete and recreate the collection if schema fields differ.",
    )
    parser.add_argument(
        "--schema-path",
        type=Path,
        default=None,
        help="Path to schema.json (defaults to <repo_root>/schema.json).",
    )
    parser.add_argument(
        "--data-path",
        type=Path,
        default=None,
        help="Path to chuon_nath_full.json (defaults to <repo_root>/chuon_nath_full.json).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    main(
        batch_size=args.batch_size,
        allow_recreate=not args.no_recreate,
        schema_path=args.schema_path,
        data_path=args.data_path,
    )
