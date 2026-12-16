import os

import typesense
from dotenv import load_dotenv

load_dotenv()


def test_search():
    client = typesense.Client(
        {
            "nodes": [
                {
                    "host": os.getenv("TYPESENSE_HOST", "localhost"),
                    "port": os.getenv("TYPESENSE_PORT", "8108"),
                    "protocol": "http",
                }
            ],
            "api_key": os.getenv(
                "TYPESENSE_API_KEY", os.getenv("TYPESENSE_API_KEY", "")
            ),
        }
    )

    search_params = {
        "q": "ក",
        "query_by": "headword,norm_headword",
        "prefix": True,  # Required for single-character or partial prefix matching in Typesense
    }

    print(
        "🔍 Searching Typesense collection 'omnisense_lexicon' for query: 'ក' (with prefix matching)..."
    )
    result = client.collections["omnisense_lexicon"].documents.search(search_params)

    hits = result.get("hits", [])
    print(f"✨ Found {len(hits)} matching document(s):")
    for hit in hits:
        doc = hit.get("document", {})
        print(
            f"  - ID: {doc.get('id')} | Headword: {doc.get('headword')} | Etym Translit: {doc.get('etym_transliterations')}"
        )


if __name__ == "__main__":
    test_search()
