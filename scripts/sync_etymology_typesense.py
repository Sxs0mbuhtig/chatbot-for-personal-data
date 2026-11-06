import os
import json
import asyncio
import aiosqlite
import typesense
from dotenv import load_dotenv

load_dotenv()

DB_PATH = os.getenv("DB_PATH", "chuon_nath_fts.db")
COLLECTION_NAME = "omnisense_lexicon"
BATCH_SIZE = 500


def get_typesense_client() -> typesense.Client:
    return typesense.Client(
        {
            "nodes": [
                {
                    "host": os.getenv("TYPESENSE_HOST", "localhost"),
                    "port": os.getenv("TYPESENSE_PORT", "8108"),
                    "protocol": os.getenv("TYPESENSE_PROTOCOL", "http"),
                }
            ],
            "api_key": os.getenv("TYPESENSE_API_KEY", "xyz"),
            "connection_timeout_seconds": 10,
        }
    )


async def fetch_dictionary_with_etymology(db_path: str):
    query = """
    SELECT 
        d.id,
        d.headword,
        d.norm_headword,
        d.definition,
        d.pos,
        GROUP_CONCAT(DISTINCT r.transliteration) AS transliterations,
        GROUP_CONCAT(DISTINCT r.language_code) AS languages,
        GROUP_CONCAT(DISTINCT r.lemma_original) AS root_lemmas,
        GROUP_CONCAT(DISTINCT e.relation_type) AS relations
    FROM dictionary d
    LEFT JOIN etymology_edges e ON d.id = e.target_lexicon_id
    LEFT JOIN etymological_roots r ON e.source_root_id = r.id
    GROUP BY d.id;
    """

    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query) as cursor:
            rows = await cursor.fetchall()

    documents = []
    for row in rows:
        doc = {
            "id": str(row["id"]),
            "headword": str(row["headword"] or ""),
            "norm_headword": str(row["norm_headword"] or ""),
            "definition": str(row["definition"] or ""),
            "pos": row["pos"],
            "sort_index": int(row["id"]),  # Fallback sort index using dictionary ID
            "etym_transliterations": (
                row["transliterations"].split(",") if row["transliterations"] else []
            ),
            "etym_languages": row["languages"].split(",") if row["languages"] else [],
            "etym_root_lemmas": (
                row["root_lemmas"].split(",") if row["root_lemmas"] else []
            ),
            "etym_relations": row["relations"].split(",") if row["relations"] else [],
        }
        documents.append(doc)

    return documents


def push_batch_to_typesense(client: typesense.Client, batch: list):
    jsonl_batch = "\n".join([json.dumps(doc) for doc in batch])
    results = client.collections[COLLECTION_NAME].documents.import_(
        jsonl_batch, {"action": "upsert"}
    )
    errors = sum(
        1 for res in results if isinstance(res, dict) and not res.get("success", True)
    )
    return len(batch) - errors, errors


async def sync_etymology_data():
    print(
        f"🔄 Reading dictionary and etymology linkages from SQLite database ({DB_PATH})..."
    )
    if not os.path.exists(DB_PATH):
        print(f"❌ Error: SQLite database '{DB_PATH}' not found.")
        return

    documents = await fetch_dictionary_with_etymology(DB_PATH)
    total_records = len(documents)
    print(f"📦 Loaded {total_records} total dictionary records for indexing.")

    if total_records == 0:
        print("ℹ️ No records found to synchronize.")
        return

    client = get_typesense_client()
    print(f"🚀 Upserting records into Typesense collection '{COLLECTION_NAME}'...")

    success_count, error_count = 0, 0
    for i in range(0, total_records, BATCH_SIZE):
        batch = documents[i : i + BATCH_SIZE]
        succeeded, failed = await asyncio.to_thread(
            push_batch_to_typesense, client, batch
        )
        success_count += succeeded
        error_count += failed
        print(
            f"  Processed [{min(i + BATCH_SIZE, total_records)}/{total_records}] documents..."
        )

    print(
        f"\n✅ Synchronization completed! Indexed: {success_count} | Failed: {error_count}"
    )


if __name__ == "__main__":
    asyncio.run(sync_etymology_data())
