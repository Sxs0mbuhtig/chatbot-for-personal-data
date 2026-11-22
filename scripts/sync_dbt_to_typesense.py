#!/usr/bin/env python3
import os
import json
import sqlite3
import logging
import subprocess
import requests
from pathlib import Path
from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("km_lexicon.dbt_to_typesense")

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=ROOT_DIR / ".env")

DB_PATH = "chuon_nath_fts.db"
TYPESENSE_HOST = "http://localhost:8108"
API_KEY = os.getenv("TYPESENSE_API_KEY", "").strip()
COLLECTION_NAME = "omnisense_lexicon"

def ensure_collection_exists():
    headers = {"X-TYPESENSE-API-KEY": API_KEY}
    res = requests.get(f"{TYPESENSE_HOST}/collections/{COLLECTION_NAME}", headers=headers)

    if res.status_code == 200:
        logger.info(f"[Sync] Collection '{COLLECTION_NAME}' already exists. Preserving existing records.")
        return

    logger.info(f"[Sync] Creating collection '{COLLECTION_NAME}' from local schema.json...")
    schema_path = ROOT_DIR / "schema.json"
    if schema_path.exists():
        schema_data = json.loads(schema_path.read_text())
        create_res = requests.post(
            f"{TYPESENSE_HOST}/collections",
            headers={**headers, "Content-Type": "application/json"},
            json=schema_data
        )
        if not create_res.ok:
            logger.error(f"[Sync] Schema creation failed ({create_res.status_code}): {create_res.text}")
            create_res.raise_for_status()
        logger.info(f"[Sync] Collection '{COLLECTION_NAME}' created successfully.")
    else:
        raise FileNotFoundError("schema.json not found in root directory.")

def sync_dbt_to_typesense():
    logger.info("[Sync] Triggering dbt model materialization...")
    subprocess.run(["dbt", "run", "--select", "regional_cognates_validated"], check=True, capture_output=True, text=True)

    ensure_collection_exists()

    sqlite_conn = sqlite3.connect(DB_PATH)
    sqlite_conn.row_factory = sqlite3.Row
    cursor = sqlite_conn.cursor()
    cursor.execute("SELECT * FROM regional_cognates_validated")
    rows = cursor.fetchall()
    sqlite_conn.close()

    json_lines = []
    for row in rows:
        doc = {
            "id": f"cog_{row['id']}",
            "headword": row["kh_lemma"] or "",
            "norm_headword": row["kh_lemma"] or "",
            "english_anchor": row["english_anchor"],
            "kh_lemma": row["kh_lemma"] or "",
            "th_lemma": row["th_lemma"] or "",
            "lo_lemma": row["lo_lemma"] or "",
            "vi_lemma": row["vi_lemma"] or "",
            "cognate_type": row["cognate_type"] or "unknown",
            "confidence_score": float(row["confidence_score"] or 1.0),
            "sort_index": int(row["id"])
        }
        json_lines.append(json.dumps(doc))

    payload = "\n".join(json_lines)
    url = f"{TYPESENSE_HOST}/collections/{COLLECTION_NAME}/documents/import?action=upsert"
    response = requests.post(url, headers={"X-TYPESENSE-API-KEY": API_KEY, "Content-Type": "text/plain"}, data=payload, timeout=5)
    response.raise_for_status()
    logger.info(f"[Sync] Successfully synchronized records to Typesense. Response: {response.text}")

if __name__ == "__main__":
    sync_dbt_to_typesense()
