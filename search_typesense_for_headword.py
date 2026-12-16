import os

import typesense
from dotenv import load_dotenv

load_dotenv()

client = typesense.Client(
    {
        "nodes": [
            {
                "host": os.getenv("TYPESENSE_HOST", "localhost"),
                "port": os.getenv("TYPESENSE_PORT", "8108"),
                "protocol": "http",
            }
        ],
        "api_key": os.getenv("TYPESENSE_API_KEY", os.getenv("TYPESENSE_API_KEY", "")),
    }
)

result = client.collections["omnisense_lexicon"].documents.search(
    {"q": "ក", "query_by": "headword"}
)

print(f"Found {result.get('found')} matching document(s) for headword 'រក/ក':")
for hit in result.get("hits", []):
    print(hit.get("document"))
