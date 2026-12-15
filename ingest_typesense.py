import json
import os
from pathlib import Path

import typesense
from dotenv import load_dotenv

from utils.formatting import clean_khmer as _canon_clean_khmer

# Load environment variables from .env
load_dotenv(override=True)

ROOT_DIR = Path(__file__).resolve().parent
TYPESENSE_API_KEY = os.getenv("TYPESENSE_API_KEY", "xyz_secret_key_123_secret_key_123")
TYPESENSE_URL = os.getenv("TYPESENSE_URL", "http://localhost:8108")

# Parse URL components for Typesense client config
client = typesense.Client(
    {
        "nodes": [
            {
                "host": TYPESENSE_URL.replace("http://", "")
                .replace("https://", "")
                .split(":")[0],
                "port": TYPESENSE_URL.split(":")[-1],
                "protocol": "http",
            }
        ],
        "api_key": TYPESENSE_API_KEY,
        "connection_timeout_seconds": 5,
    }
)


def clean_khmer(*args, **kwargs):
    return _canon_clean_khmer(*args, **kwargs)


def main():
    # Load shared enterprise schema from schema.json
    schema_path = ROOT_DIR / "schema.json"
    if not schema_path.exists():
        raise FileNotFoundError("schema.json not found in root directory.")

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    collection_name = schema["name"]

    # Verify active collection schema against schema.json on startup
    needs_recreation = False
    try:
        existing_collection = client.collections[collection_name].retrieve()
        existing_fields = {f["name"] for f in existing_collection.get("fields", [])}
        required_fields = {f["name"] for f in schema["fields"]}

        if existing_fields != required_fields:
            print(
                f"[Info] Schema mismatch detected in collection '{collection_name}'. Recreating..."
            )
            needs_recreation = True
        else:
            print("[Info] Active collection schema matches schema.json perfectly.")
    except (OSError, RuntimeError, ValueError):
        print(f"[Info] Collection '{collection_name}' does not exist yet. Creating...")
        needs_recreation = True

    if needs_recreation:
        try:
            client.collections[collection_name].delete()
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"[Info] Skipped deleting collection '{collection_name}': {exc}")
        client.collections.create(schema)
        print(
            f"[Info] Collection '{collection_name}' created successfully from schema.json."
        )

    chuon_nath_path = ROOT_DIR / "chuon_nath_full.json"
    if not chuon_nath_path.exists():
        raise FileNotFoundError("chuon_nath_full.json not found.")

    with open(chuon_nath_path, "r", encoding="utf-8") as f:
        raw_data = json.load(f)

    documents = []
    for idx, entry in enumerate(raw_data, start=1):
        hw = str(entry.get("t_main") or "").strip()
        defn = str(entry.get("t_exp") or "").strip()
        pos = str(entry.get("t_pos") or "").strip()

        if not hw:
            continue

        documents.append(
            {
                "id": str(idx),
                "headword": hw,
                "norm_headword": clean_khmer(hw),
                "canonical_headword": hw,
                "definition": defn,
                "pos": pos if pos else "ន.",
                "phonetic_ipa": f"/{hw}/",
                "source_title": "វចនានុក្រមជួន ណាត (ចេញផ្សាយគ្រឹះសករាជ ១៩៦៧)",
                "sort_index": idx,
            }
        )

    # Batch import in chunks of 2000
    batch_size = 2000
    for i in range(0, len(documents), batch_size):
        batch = documents[i : i + batch_size]
        client.collections[collection_name].documents.import_(
            batch, {"action": "upsert"}
        )

    print(
        f"Successfully ingested {len(documents)} enterprise records into Typesense collection '{collection_name}'!"
    )


if __name__ == "__main__":
    main()
