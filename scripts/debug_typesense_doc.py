from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import typesense
from dotenv import load_dotenv


def _resolve_repo_root() -> Path:
    """Locate the km_lexicon repository root."""
    here = Path(__file__).resolve()
    candidates = [
        here.parent.parent,
        here.parent,
        Path("/home/sam_workstation/km_lexicon"),
    ]
    for candidate in candidates:
        if (
            (candidate / ".env").is_file()
            or (candidate / "docker-compose.yml").is_file()
            or (candidate / "pyproject.toml").is_file()
        ):
            return candidate
    return here.parent.parent


ROOT_DIR = _resolve_repo_root()
ENV_FILE = ROOT_DIR / ".env"

# Force loading .env from the km_lexicon root
load_dotenv(dotenv_path=ENV_FILE, override=True)


def _resolve_typesense_config() -> tuple[str, str, int, str, float, str]:
    """Resolve Typesense connection parameters strictly from root .env / env."""
    api_key = (os.getenv("TYPESENSE_API_KEY") or "").strip().rstrip("\r")
    if not api_key:
        raise RuntimeError(
            f"TYPESENSE_API_KEY is missing or empty. Set it in {ENV_FILE}."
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

    timeout_raw = (os.getenv("TYPESENSE_TIMEOUT") or "5").strip()
    try:
        timeout = max(1.0, float(timeout_raw))
    except ValueError:
        timeout = 5.0

    collection = (
        os.getenv("TYPESENSE_COLLECTION")
        or os.getenv("TYPESENSE_INDEX_COLLECTION")
        or "omnisense_lexicon"
    ).strip()

    return protocol, host, port, api_key, timeout, collection


def _build_client(
    protocol: str, host: str, port: int, api_key: str, timeout: float
) -> typesense.Client:
    return typesense.Client(
        {
            "nodes": [{"host": host, "port": port, "protocol": protocol}],
            "api_key": api_key,
            "connection_timeout_seconds": timeout,
        }
    )


def debug_document(
    collection_name: str | None = None,
    doc_id: str = "1",
    query: str = "*",
    per_page: int = 25,
) -> dict[str, Any] | None:
    """Inspect Typesense documents for etymology/transliteration fields and fetch fallback doc."""
    protocol, host, port, api_key, timeout, default_col = _resolve_typesense_config()
    target_collection = (collection_name or default_col).strip()
    client = _build_client(protocol, host, port, api_key, timeout)

    print(
        f"[INFO] Connecting to Typesense {protocol}://{host}:{port} "
        f"(collection='{target_collection}', env='{ENV_FILE}')"
    )

    t0 = time.perf_counter()
    search_params: dict[str, Any] = {
        "q": query,
        "query_by": "headword,norm_headword",
        "per_page": max(1, min(per_page, 250)),
        "include_fields": "id,headword,norm_headword,pos,etym_transliterations,root_origin_taxonomy",
    }
    result = client.collections[target_collection].documents.search(search_params)
    search_ms = (time.perf_counter() - t0) * 1000

    hits = result.get("hits", [])
    print(
        f"[INFO] Search completed in {search_ms:.1f} ms (hits={len(hits)}, found={result.get('found', 0)})."
    )

    for hit in hits:
        doc = hit.get("document") or {}
        etym_val = doc.get("etym_transliterations") or doc.get("root_origin_taxonomy")
        if etym_val:
            full_doc = (
                client.collections[target_collection]
                .documents[str(doc.get("id"))]
                .retrieve()
            )
            print("[OK] Found document with etymology metadata:")
            print(f"  - ID: {full_doc.get('id')}")
            print(f"  - Headword: {full_doc.get('headword')}")
            print(f"  - etym_transliterations: {full_doc.get('etym_transliterations')}")
            if "root_origin_taxonomy" in full_doc:
                print(
                    f"  - root_origin_taxonomy: {full_doc.get('root_origin_taxonomy')}"
                )
            return full_doc

    print(
        f"[WARN] No documents in top {len(hits)} search hits contained etymology fields. "
        f"Checking document ID '{doc_id}' directly..."
    )
    t1 = time.perf_counter()
    try:
        target_doc = (
            client.collections[target_collection].documents[str(doc_id)].retrieve()
        )
        fetch_ms = (time.perf_counter() - t1) * 1000
        print(f"[OK] Retrieved document ID '{doc_id}' in {fetch_ms:.1f} ms:")
        print(json.dumps(target_doc, ensure_ascii=False, indent=2))
        return target_doc
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f"[ERROR] Could not retrieve document ID '{doc_id}': {exc}")
        return None


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Debug Typesense lexicon document fields and latency."
    )
    parser.add_argument(
        "--collection",
        type=str,
        default=None,
        help="Target Typesense collection name (defaults to TYPESENSE_COLLECTION or omnisense_lexicon).",
    )
    parser.add_argument(
        "--doc-id",
        type=str,
        default="1",
        help="Fallback document ID to retrieve directly if no hit matches (default: '1').",
    )
    parser.add_argument(
        "--query",
        type=str,
        default="*",
        help="Search query string (default: '*').",
    )
    parser.add_argument(
        "--per-page",
        type=int,
        default=25,
        help="Number of hits to inspect per page (default: 25).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    debug_document(
        collection_name=args.collection,
        doc_id=args.doc_id,
        query=args.query,
        per_page=args.per_page,
    )
