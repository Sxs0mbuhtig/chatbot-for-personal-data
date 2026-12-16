import json
import os

import typesense
from dotenv import load_dotenv

load_dotenv()


def recreate_collection():
    client = typesense.Client(
        {
            "nodes": [
                {
                    "host": os.getenv("TYPESENSE_HOST", "localhost"),
                    "port": os.getenv("TYPESENSE_PORT", "8108"),
                    "protocol": os.getenv("TYPESENSE_PROTOCOL", "http"),
                }
            ],
            "api_key": os.getenv(
                "TYPESENSE_API_KEY", os.getenv("TYPESENSE_API_KEY", "")
            ),
            "connection_timeout_seconds": 5,
        }
    )

    collection_name = "omnisense_lexicon"

    try:
        client.collections[collection_name].delete()
        print(f"🗑️ Dropped existing collection '{collection_name}'.")
    except (OSError, RuntimeError, ValueError):
        print(f"ℹ️ Collection '{collection_name}' did not exist on server.")

    schema_path = "schema.json"
    with open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)

    client.collections.create(schema)
    print(f"✅ Successfully created collection '{collection_name}' from {schema_path}!")


if __name__ == "__main__":
    recreate_collection()
