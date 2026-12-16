import json
import logging
import os

import typesense

from utils.formatting import clean_khmer as _canon_clean_khmer

client = typesense.Client(
    {
        "nodes": [{"host": "localhost", "port": "8108", "protocol": "http"}],
        "api_key": os.getenv("TYPESENSE_API_KEY", ""),
        "connection_timeout_seconds": 15,
    }
)

schema = {
    "name": "omnisense_lexicon",
    "fields": [
        {"name": "headword", "type": "string", "infix": True},
        {"name": "norm_headword", "type": "string", "infix": True},
        {"name": "pos", "type": "string", "optional": True, "facet": True},
        {"name": "definition", "type": "string"},
        {"name": "source", "type": "string", "facet": True},
        {"name": "domain", "type": "string", "optional": True, "facet": True},
        {"name": "roots", "type": "string[]", "optional": True},
        {"name": "etymology", "type": "string", "optional": True},
    ],
}


def clean_khmer(*args, **kwargs):
    return _canon_clean_khmer(*args, **kwargs)


def extract_roots(headword: str) -> list:
    prefixes = ["ក", "ដើម", "ចុង", "មាត់", "ផ្លែ", "ខ្នង", "ពោះ", "ក្បាល", "ពក"]
    for prefix in prefixes:
        if headword.startswith(prefix) and len(headword) > len(prefix):
            return [prefix, headword[len(prefix) :]]
    return [headword]


def load_chuon_nath(filepath: str) -> list:
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    docs = []
    for idx, entry in enumerate(data, start=1):
        hw = str(entry.get("t_main") or "").strip()
        defn = str(entry.get("t_exp") or "").strip()
        pos = str(entry.get("t_pos") or "").strip()
        if not hw:
            continue

        docs.append(
            {
                "id": f"cn_{idx}",
                "headword": hw,
                "norm_headword": clean_khmer(hw),
                "pos": pos,
                "definition": defn,
                "source": "Chuon Nath (1967)",
                "domain": "Classical / Literary",
                "roots": extract_roots(hw),
            }
        )
    return docs


logger = logging.getLogger(__name__)


if __name__ == "__main__":
    try:
        client.collections["omnisense_lexicon"].delete()
    except (OSError, RuntimeError, ValueError):
        logger.debug("Collection 'omnisense_lexicon' not present before recreation")

    client.collections.create(schema)
    docs = load_chuon_nath("chuon_nath_full.json")
    if docs:
        client.collections["omnisense_lexicon"].documents.import_(
            docs, {"action": "create"}
        )
        print(f"Successfully indexed {len(docs)} entries!")
