import os

import typesense
from dotenv import load_dotenv

load_dotenv()


def debug_document():
    client = typesense.Client(
        {
            "nodes": [
                {
                    "host": os.getenv("TYPESENSE_HOST", "localhost"),
                    "port": os.getenv("TYPESENSE_PORT", "8108"),
                    "protocol": os.getenv("TYPESENSE_PROTOCOL", "http"),
                }
            ],
            "api_key": os.getenv("TYPESENSE_API_KEY", "xyz"),
            "connection_timeout_seconds": 5,
        }
    )

    collection_name = "omnisense_lexicon"

    print("🔍 Fetching documents from Typesense to check etymology fields...")
    result = client.collections[collection_name].documents.search(
        {"q": "*", "query_by": "headword", "per_page": 5}
    )

    hits = result.get("hits", [])
    for hit in hits:
        doc = hit.get("document", {})
        if doc.get("etym_transliterations"):
            print("✅ Found document with etymology:")
            print(f"  - ID: {doc.get('id')}")
            print(f"  - Headword: {doc.get('headword')}")
            print(f"  - Etym Transliterations: {doc.get('etym_transliterations')}")
            return

    print(
        "⚠️ No documents in the first 5 results contain etym_transliterations. Let's check document ID '1' directly:"
    )
    try:
        doc_1 = client.collections[collection_name].documents["1"].retrieve()
        print(doc_1)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as e:
        print(f"❌ Could not retrieve document ID '1': {e}")


if __name__ == "__main__":
    debug_document()
