import os

import typesense
from dotenv import load_dotenv

load_dotenv()


def inspect_collection():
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

    print(f"📋 Fetching collection schema for '{collection_name}'...")
    schema = client.collections[collection_name].retrieve()
    for field in schema.get("fields", []):
        print(
            f"  - Field: {field.get('name')} | Type: {field.get('type')} | Facet: {field.get('facet', False)}"
        )

    print("\n🔍 Searching for any document with etym_transliterations...")
    result = client.collections[collection_name].documents.search(
        {"q": "dharma", "query_by": "etym_transliterations", "prefix": False}
    )

    hits = result.get("hits", [])
    print(f"✨ Found {len(hits)} hit(s) querying etym_transliterations directly.")
    for hit in hits:
        print(hit.get("document"))


if __name__ == "__main__":
    inspect_collection()
