from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import requests


def _resolve_repo_root() -> Path:
    here = Path(__file__).resolve()
    for candidate in (
        here.parent,
        here.parent.parent,
        Path("/home/sam_workstation/km_lexicon"),
    ):
        if (candidate / ".env").is_file() or (
            candidate / "docker-compose.yml"
        ).is_file():
            return candidate
    return here.parent


ROOT_DIR = _resolve_repo_root()
ENV_FILE = ROOT_DIR / ".env"


def _load_root_dotenv(env_path: Path) -> dict[str, str]:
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
        val = val.strip().rstrip("\r")
        if len(val) >= 2 and (
            (val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")
        ):
            val = val[1:-1]
        values[key.strip()] = val
    return values


def _get_setting(env_map: dict[str, str], key: str, default: str = "") -> str:
    return (env_map.get(key) or os.getenv(key) or default).strip().rstrip("\r")


_ENV = _load_root_dotenv(ENV_FILE)
HA_PROXY_URL = _get_setting(_ENV, "HA_PROXY_URL", "http://127.0.0.1:11435/api/generate")
HA_PROXY_MODEL = _get_setting(_ENV, "HA_PROXY_MODEL", "qwen2.5-coder:14b")
TYPESENSE_BASE_URL = _get_setting(
    _ENV, "TYPESENSE_URL", "http://127.0.0.1:8108"
).rstrip("/")
TYPESENSE_COLLECTION = _get_setting(_ENV, "TYPESENSE_COLLECTION", "omnisense_lexicon")
TYPESENSE_API_KEY = _get_setting(_ENV, "TYPESENSE_API_KEY", "")
REQUEST_TIMEOUT_S = float(_get_setting(_ENV, "TYPESENSE_TIMEOUT", "15.0") or "15.0")


def _build_session() -> requests.Session:
    if not TYPESENSE_API_KEY:
        raise RuntimeError(
            f"TYPESENSE_API_KEY is missing in {ENV_FILE} and environment."
        )
    session = requests.Session()
    session.headers.update(
        {
            "X-TYPESENSE-API-KEY": TYPESENSE_API_KEY,
            "Content-Type": "application/json",
        }
    )
    return session


def parse_entry_via_local_ai(
    raw_json: dict[str, Any] | list[Any],
    session: requests.Session | None = None,
    model: str = HA_PROXY_MODEL,
) -> dict[str, Any]:
    """Normalize and structure lexicon payloads via the local HAProxy gateway."""
    payload = {
        "model": model,
        "prompt": (
            "Normalize and structure this JSON for Typesense indexing adhering to the "
            "audit requirements (scriptio continua, ZWSP, live/dead syllables): "
            f"{json.dumps(raw_json, ensure_ascii=False)}"
        ),
        "stream": False,
    }
    client = session or requests
    resp = client.post(HA_PROXY_URL, json=payload, timeout=REQUEST_TIMEOUT_S)
    resp.raise_for_status()
    return resp.json()


def import_documents_batch(
    documents: list[dict[str, Any]],
    collection: str = TYPESENSE_COLLECTION,
    batch_size: int = 1000,
    action: str = "upsert",
    session: requests.Session | None = None,
) -> int:
    """Import documents into Typesense in chunks using a pooled session and JSONL payload."""
    if not documents:
        return 0
    owns_session = session is None
    client = session or _build_session()
    endpoint = f"{TYPESENSE_BASE_URL}/collections/{collection}/documents/import"
    safe_batch = max(1, int(batch_size))
    imported = 0

    try:
        for start in range(0, len(documents), safe_batch):
            chunk = documents[start : start + safe_batch]
            jsonl_body = "\n".join(json.dumps(doc, ensure_ascii=False) for doc in chunk)
            resp = client.post(
                endpoint,
                params={"action": action},
                data=jsonl_body.encode("utf-8"),
                timeout=REQUEST_TIMEOUT_S,
            )
            resp.raise_for_status()
            imported += len(chunk)
    finally:
        if owns_session:
            client.close()

    return imported


def main(batch_size: int = 1000, collection: str = TYPESENSE_COLLECTION) -> None:
    t0 = time.perf_counter()
    session = _build_session()
    try:
        print(
            f"[INFO] Pipeline ready | env={ENV_FILE} | ha_proxy={HA_PROXY_URL} "
            f"| typesense={TYPESENSE_BASE_URL} | collection={collection} | batch_size={batch_size}"
        )
    finally:
        session.close()
    print(f"[DONE] Initialized in {(time.perf_counter() - t0) * 1000:.1f} ms.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="km_lexicon Typesense ingestion pipeline."
    )
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--collection", type=str, default=TYPESENSE_COLLECTION)
    args = parser.parse_args()
    main(batch_size=args.batch_size, collection=args.collection)
