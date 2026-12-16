from __future__ import annotations

import argparse
import json
import os
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import typesense

try:
    from khmer_normalizer import normalize_khmer_orthography as _raw_normalize_khmer
except ImportError:

    def _raw_normalize_khmer(text: str) -> str:
        return text


@lru_cache(maxsize=65536)
def normalize_khmer_orthography(text: str) -> str:
    """Cached Khmer orthographic normalizer for fast batch indexing."""
    if not text:
        return ""
    return _raw_normalize_khmer(text)


def _resolve_repo_root() -> Path:
    """Locate the km_lexicon repository root."""
    here = Path(__file__).resolve()
    for candidate in (
        here.parent,
        here.parent.parent,
        Path("/home/sam_workstation/km_lexicon"),
    ):
        if (
            (candidate / ".env").is_file()
            or (candidate / "pyproject.toml").is_file()
            or (candidate / "docker-compose.yml").is_file()
        ):
            return candidate
    return here.parent


REPO_ROOT = _resolve_repo_root()
ENV_FILE = REPO_ROOT / ".env"


def _load_dotenv_file(env_path: Path) -> dict[str, str]:
    """Parse key-value pairs from the km_lexicon root .env file."""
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
        key = key.strip()
        val = val.strip().rstrip("\r")
        if len(val) >= 2 and (
            (val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")
        ):
            val = val[1:-1]
        values[key] = val
    return values


def _parse_typesense_endpoint(
    dotenv_values: dict[str, str],
) -> tuple[str, str, int, str]:
    """Resolve protocol, host, port, and API key from process env first, then .env."""
    api_key = (
        (os.getenv("TYPESENSE_API_KEY") or dotenv_values.get("TYPESENSE_API_KEY") or "")
        .strip()
        .rstrip("\r")
    )

    raw_url = (
        (os.getenv("TYPESENSE_URL") or dotenv_values.get("TYPESENSE_URL") or "")
        .strip()
        .rstrip("/")
    )

    if raw_url:
        if "://" in raw_url:
            protocol, rest = raw_url.split("://", 1)
        else:
            protocol, rest = "http", raw_url
        host_port = rest.split("/", 1)[0]
        if ":" in host_port:
            host, port_str = host_port.rsplit(":", 1)
        else:
            host, port_str = host_port, ("443" if protocol == "https" else "8108")
        try:
            port = int(port_str)
        except ValueError:
            port = 8108
        return protocol, host, port, api_key

    protocol = (
        os.getenv("TYPESENSE_PROTOCOL")
        or dotenv_values.get("TYPESENSE_PROTOCOL")
        or "http"
    ).strip()
    host = (
        os.getenv("TYPESENSE_HOST")
        or dotenv_values.get("TYPESENSE_HOST")
        or "127.0.0.1"
    ).strip()
    port_raw = (
        os.getenv("TYPESENSE_PORT") or dotenv_values.get("TYPESENSE_PORT") or "8108"
    ).strip()
    try:
        port = int(port_raw)
    except ValueError:
        port = 8108

    return protocol, host, port, api_key


_DOTENV_VARS = _load_dotenv_file(ENV_FILE)
TS_PROTOCOL, TS_HOST, TS_PORT, TS_KEY = _parse_typesense_endpoint(_DOTENV_VARS)

if not TS_KEY:
    raise RuntimeError(
        f"TYPESENSE_API_KEY is missing or empty in {ENV_FILE} and environment."
    )

client = typesense.Client(
    {
        "nodes": [{"host": TS_HOST, "port": TS_PORT, "protocol": TS_PROTOCOL}],
        "api_key": TS_KEY,
        "connection_timeout_seconds": 15,
    }
)

COLLECTION_NAME = (
    _DOTENV_VARS.get("TYPESENSE_COLLECTION")
    or os.getenv("TYPESENSE_COLLECTION")
    or "omnisense_lexicon"
)
DEFAULT_BATCH_SIZE = 1000

# Managed Dictionary Matrix for Derivations & Orthographic Variants
LEXICON_ENTRIES: list[dict[str, Any]] = [
    {
        "id": "entry_kamnot_tra_canonical",
        "headword": "កំណត់ត្រា",
        "pos": "ន.",
        "definition": "ការកត់ត្រា, អ្វីៗដែលគេកត់ត្រាទុកជាព័ត៌មានឬឯកសារអំពីព្រឹត្តិការណ៍ រឿងរ៉ាវ ឬបញ្ហាផ្សេងៗ : កំណត់ត្រាប្រចាំថ្ងៃ, កំណត់ត្រាប្រវត្តិសាស្ត្រ។",
        "source_title": "វចនានុក្រមជួនណាត",
        "is_official_chuon_nath": True,
        "is_variant": False,
        "is_unofficial": False,
        "canonical_headword": "កំណត់ត្រា",
        "phonetic_ipa": "kɑm.nɑt.traː",
        "phonetic_km": "កំ-ណាត់-ត្រា",
        "roots": ["កត់", "ត្រា"],
        "variants": ["កំនត់ត្រា", "កម្នត់ត្រា"],
    },
    {
        "id": "entry_kamnot_tra_variant_nikahit",
        "headword": "កំនត់ត្រា",
        "pos": "ន.",
        "definition": "ការកត់ត្រា, អ្វីៗដែលគេកត់ត្រាទុកជាព័ត៌មានឬឯកសារអំពីព្រឹត្តិការណ៍ រឿងរ៉ាវ ឬបញ្ហាផ្សេងៗ : កំណត់ត្រាប្រចាំថ្ងៃ, កំណត់ត្រាប្រវត្តិសាស្ត្រ។",
        "source_title": "ទម្រង់អក្ខរាវិរុទ្ធមិនផ្លូវការ (Unofficial Variant)",
        "is_official_chuon_nath": False,
        "is_variant": True,
        "is_unofficial": True,
        "canonical_headword": "កំណត់ត្រា",
        "orthographic_warning": "សំណេរ «កំនត់ត្រា» ត្រូវបានប្រប្រើប្រាស់ក្នុងឯកសារមួយចំនួន ប៉ុន្តែមិនត្រូវបានណែនាំឱ្យប្រើប្រាស់តាមវចនានុក្រមសម្ដេចព្រះសង្ឃរាជ ជួន ណាត ឡើយ។ ទម្រង់បទដ្ឋានផ្លូវការត្រឹមត្រូវគឺ «កំណត់ត្រា» (ប្រើប្រាស់ ំណ)។",
        "chuon_nath_guidance": "ទម្រង់បទដ្ឋានផ្លូវការត្រឹមត្រូវគឺ «កំណត់ត្រា» (ប្រើប្រាស់ ំណ)។",
        "roots": ["កត់", "ត្រា"],
        "variants": [],
    },
    {
        "id": "entry_kamnot_tra_typo_coeng",
        "headword": "កម្នត់ត្រា",
        "pos": "ន.",
        "definition": "ការកត់ត្រា, អ្វីៗដែលគេកត់ត្រាទុកជាព័ត៌មានឬឯកសារអំពីព្រឹត្តិការណ៍ រឿងរ៉ាវ ឬបញ្ហាផ្សេងៗ : កំណត់ត្រាប្រចាំថ្ងៃ, កំណត់ត្រាប្រវត្តិសាស្ត្រ។",
        "source_title": "ការភាន់ច្រឡំអក្ខរាវិរុទ្ធ (Typographical Error)",
        "is_official_chuon_nath": False,
        "is_variant": True,
        "is_unofficial": True,
        "canonical_headword": "កំណត់ត្រា",
        "orthographic_warning": "ពាក្យ «កម្នត់ត្រា» ជាកំហុសអក្ខរាវិរុទ្ធ (ការច្រឡំរវាងជើង «្» និងស្រៈ «ំណ»)។ សូមពិនិត្យពាក្យត្រឹមត្រូវ ៖ «កំណត់ត្រា»។",
        "chuon_nath_guidance": "សូមពិនិត្យពាក្យត្រឹមត្រូវ ៖ «កំណត់ត្រា»។",
        "roots": ["កត់", "ត្រា"],
        "variants": [],
    },
]


def _build_schema(collection_name: str) -> dict[str, Any]:
    return {
        "name": collection_name,
        "fields": [
            {"name": "headword", "type": "string", "infix": True},
            {"name": "norm_headword", "type": "string", "infix": True},
            {"name": "pos", "type": "string", "facet": True, "optional": True},
            {"name": "definition", "type": "string"},
            {"name": "source_title", "type": "string", "facet": True},
            {
                "name": "is_official_chuon_nath",
                "type": "bool",
                "optional": True,
                "facet": True,
            },
            {"name": "is_variant", "type": "bool", "optional": True, "facet": True},
            {"name": "is_unofficial", "type": "bool", "optional": True, "facet": True},
            {
                "name": "canonical_headword",
                "type": "string",
                "optional": True,
                "infix": True,
            },
            {"name": "orthographic_warning", "type": "string", "optional": True},
            {"name": "chuon_nath_guidance", "type": "string", "optional": True},
            {"name": "phonetic_ipa", "type": "string", "optional": True},
            {"name": "phonetic_km", "type": "string", "optional": True},
            {"name": "roots", "type": "string[]", "optional": True},
            {"name": "variants", "type": "string[]", "optional": True, "infix": True},
            {"name": "sort_index", "type": "int32"},
        ],
        "default_sorting_field": "sort_index",
    }


def ensure_schema_exists(
    recreate: bool = False, collection_name: str = COLLECTION_NAME
) -> None:
    schema = _build_schema(collection_name)

    try:
        if recreate:
            client.collections[collection_name].delete()
            client.collections.create(schema)
        else:
            client.collections[collection_name].retrieve()
    except typesense.exceptions.ObjectNotFound:
        client.collections.create(schema)


def register_khmer_synonyms(collection_name: str = COLLECTION_NAME) -> None:
    """Configures synonym sets for orthographic variants."""
    synonym_rules = [
        {
            "id": "kamnot_orthography_cluster",
            "synonyms": ["កំណត់ត្រា", "កំនត់ត្រា", "កម្នត់ត្រា"],
        }
    ]

    for rule in synonym_rules:
        syn_id = rule["id"]
        try:
            client.collections[collection_name].synonyms.upsert(syn_id, rule)
            print(f"Registered synonym set: {syn_id}")
        except (OSError, RuntimeError, ValueError, AttributeError, KeyError) as e:
            try:
                client.synonym_sets[syn_id].upsert(rule)
            except (
                OSError,
                RuntimeError,
                ValueError,
                AttributeError,
                KeyError,
            ) as inner_e:
                print(
                    f"[Synonym Config Warning] Failed to register synonym set '{syn_id}': {e} | {inner_e}"
                )


def _normalize_str_list(raw_val: Any) -> list[str]:
    if not isinstance(raw_val, list):
        return []
    return [
        str(item).strip() for item in raw_val if item is not None and str(item).strip()
    ]


def _format_document(doc: dict[str, Any], idx: int) -> dict[str, Any] | None:
    headword = str(doc.get("t_main") or doc.get("headword") or "").strip()
    if not headword:
        return None

    is_official = doc.get("is_official_chuon_nath")
    if is_official is None:
        source = str(doc.get("source_title") or "វចនានុក្រមជួនណាត").strip()
        is_official = (not bool(doc.get("is_variant", False))) and (
            source == "វចនានុក្រមជួនណាត"
        )

    payload: dict[str, Any] = {
        "id": str(doc.get("id") or f"doc_{idx}"),
        "headword": headword,
        "norm_headword": normalize_khmer_orthography(headword),
        "pos": str(doc.get("t_pos") or doc.get("pos") or "ន.").strip(),
        "definition": str(doc.get("t_exp") or doc.get("definition") or "").strip(),
        "source_title": str(
            doc.get("source_title")
            or ("វចនានុក្រមជួនណាត" if is_official else "ទម្រង់អក្ខរាវិរុទ្ធមិនផ្លូវការ")
        ).strip(),
        "is_official_chuon_nath": bool(is_official),
        "is_variant": bool(doc.get("is_variant", False)),
        "is_unofficial": bool(doc.get("is_unofficial", not is_official)),
        "sort_index": int(doc.get("sort_index", idx + 1)),
    }

    if doc.get("canonical_headword"):
        payload["canonical_headword"] = str(doc["canonical_headword"]).strip()

    warning_val = doc.get("orthographic_warning") or doc.get("orthographic_note")
    if warning_val:
        payload["orthographic_warning"] = str(warning_val).strip()

    if doc.get("chuon_nath_guidance"):
        payload["chuon_nath_guidance"] = str(doc["chuon_nath_guidance"]).strip()
    if doc.get("phonetic_ipa"):
        payload["phonetic_ipa"] = str(doc["phonetic_ipa"]).strip()
    if doc.get("phonetic_km"):
        payload["phonetic_km"] = str(doc["phonetic_km"]).strip()

    roots = _normalize_str_list(doc.get("roots"))
    if roots:
        payload["roots"] = roots

    variants = _normalize_str_list(doc.get("variants"))
    if variants:
        payload["variants"] = variants

    return payload


def _resolve_json_path(json_path: str | None) -> Path:
    if json_path:
        p = Path(json_path)
        return p if p.is_absolute() else (REPO_ROOT / p)
    for candidate in (REPO_ROOT / "chuon_nath_full.json", Path("chuon_nath_full.json")):
        if candidate.is_file():
            return candidate
    return REPO_ROOT / "chuon_nath_full.json"


def populate_typesense(
    recreate: bool = True,
    batch_size: int = DEFAULT_BATCH_SIZE,
    json_path: str | None = None,
    collection_name: str = COLLECTION_NAME,
) -> int:
    start_ts = time.perf_counter()
    ensure_schema_exists(recreate=recreate, collection_name=collection_name)

    resolved_json = _resolve_json_path(json_path)
    raw_docs: list[dict[str, Any]] = []
    if resolved_json.is_file():
        with resolved_json.open("r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, list):
                raw_docs.extend(loaded)

    raw_docs.extend(LEXICON_ENTRIES)

    documents: list[dict[str, Any]] = []
    for idx, raw_doc in enumerate(raw_docs):
        if not isinstance(raw_doc, dict):
            continue
        formatted = _format_document(raw_doc, idx)
        if formatted is not None:
            documents.append(formatted)

    safe_batch_size = max(1, int(batch_size))
    docs_api = client.collections[collection_name].documents

    for start in range(0, len(documents), safe_batch_size):
        chunk = documents[start : start + safe_batch_size]
        docs_api.import_(chunk, {"action": "emplace", "batch_size": len(chunk)})

    register_khmer_synonyms(collection_name=collection_name)
    elapsed_s = time.perf_counter() - start_ts
    print(
        f"Successfully indexed {len(documents)} documents to '{collection_name}' "
        f"in {elapsed_s:.2f}s (batch_size={safe_batch_size})."
    )
    return len(documents)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Index km_lexicon entries into Typesense."
    )
    parser.add_argument(
        "--no-recreate",
        action="store_true",
        help="Keep existing collection schema instead of deleting and recreating it.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Batch size for Typesense document import (default: {DEFAULT_BATCH_SIZE}).",
    )
    parser.add_argument(
        "--json-path",
        type=str,
        default=None,
        help="Optional path to chuon_nath_full.json.",
    )
    parser.add_argument(
        "--collection",
        type=str,
        default=COLLECTION_NAME,
        help=f"Target Typesense collection name (default: {COLLECTION_NAME}).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    populate_typesense(
        recreate=not args.no_recreate,
        batch_size=args.batch_size,
        json_path=args.json_path,
        collection_name=args.collection,
    )
