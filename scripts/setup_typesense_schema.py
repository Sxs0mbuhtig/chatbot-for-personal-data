from __future__ import annotations

import argparse
import logging
import os
import sys
from typing import Any

# Ensure repository root is importable when invoked directly as a script.
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

import typesense

from app.config import settings

logger = logging.getLogger("km_lexicon.typesense_schema")

SYNONYM_CLUSTERS: list[dict[str, Any]] = [
    {
        "id": "kamnot_orthography_cluster",
        "synonyms": ["កំណត់ត្រា", "កំនត់ត្រា", "កម្នត់ត្រា"],
    },
    {"id": "kantrai_orthography_cluster", "synonyms": ["កន្ត្រៃ", "កន់ត្រៃ"]},
    {"id": "chamnong_orthography_cluster", "synonyms": ["ចំណង់", "ចំនង់"]},
    {"id": "damrong_orthography_cluster", "synonyms": ["តម្រង់", "ដំរង់"]},
    {"id": "computer_orthography_cluster", "synonyms": ["កុំព្យូទ័រ", "កុមព្យូទ័រ"]},
]


def get_typesense_client() -> typesense.Client:
    """Builds a Typesense client configured from application settings."""
    return typesense.Client(
        {
            "nodes": [
                {
                    "host": settings.TYPESENSE_HOST,
                    "port": settings.TYPESENSE_PORT,
                    "protocol": "http",
                },
            ],
            "api_key": settings.TYPESENSE_API_KEY,
            "connection_timeout_seconds": 5,
        },
    )


def get_schema_definition(collection_name: str | None = None) -> dict[str, Any]:
    """Returns the Typesense collection schema definition for Khmer lexicon entries."""
    name = collection_name or settings.TYPESENSE_COLLECTION
    return {
        "name": name,
        "fields": [
            {"name": "headword", "type": "string", "infix": True},
            {"name": "norm_headword", "type": "string", "infix": True},
            {
                "name": "canonical_headword",
                "type": "string",
                "optional": True,
                "infix": True,
            },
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
            {"name": "orthographic_warning", "type": "string", "optional": True},
            {"name": "chuon_nath_guidance", "type": "string", "optional": True},
            {"name": "phonetic_ipa", "type": "string", "optional": True},
            {"name": "phonetic_km", "type": "string", "optional": True},
            {"name": "roots", "type": "string[]", "optional": True},
            {"name": "variants", "type": "string[]", "optional": True, "infix": True},
            {
                "name": "vector_embedding",
                "type": "float[]",
                "num_dim": 384,
                "optional": True,
            },
            {"name": "sort_index", "type": "int32"},
        ],
        "default_sorting_field": "sort_index",
    }


def _sync_synonyms(client: typesense.Client, collection_name: str) -> bool:
    """Upserts orthographic synonym clusters for the target collection."""
    all_ok = True
    for rule in SYNONYM_CLUSTERS:
        syn_id = str(rule["id"])
        payload = {"synonyms": list(rule["synonyms"])}
        try:
            client.collections[collection_name].synonyms.upsert(syn_id, payload)
            logger.info("Registered synonym cluster: %s", syn_id)
        except (
            typesense.exceptions.TypesenseClientError,
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
        ) as err:
            all_ok = False
            logger.warning("Failed to register synonym '%s': %s", syn_id, err)
    return all_ok


def setup_typesense_collection(
    client: typesense.Client | None = None,
    *,
    recreate: bool = False,
    collection_name: str | None = None,
) -> bool:
    """Creates or verifies the Typesense collection and registers orthographic synonyms."""
    active_client = client if client is not None else get_typesense_client()
    target_collection = collection_name or settings.TYPESENSE_COLLECTION
    schema = get_schema_definition(target_collection)

    try:
        if recreate:
            try:
                active_client.collections[target_collection].delete()
                logger.info("Deleted existing collection '%s'.", target_collection)
            except typesense.exceptions.ObjectNotFound:
                logger.info(
                    "Collection '%s' did not exist before recreate; proceeding to create.",
                    target_collection,
                )
            active_client.collections.create(schema)
            logger.info("Created collection '%s'.", target_collection)
        else:
            active_client.collections[target_collection].retrieve()
            logger.info("Collection '%s' already exists.", target_collection)
    except typesense.exceptions.ObjectNotFound:
        try:
            active_client.collections.create(schema)
            logger.info("Created collection '%s'.", target_collection)
        except (
            typesense.exceptions.TypesenseClientError,
            OSError,
            RuntimeError,
            ValueError,
            TypeError,
        ) as err:
            logger.error(
                "Failed creating collection '%s': %s",
                target_collection,
                err,
            )
            return False
    except (
        typesense.exceptions.TypesenseClientError,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
    ) as err:
        logger.warning("Typesense connection warning: %s", err)
        return False

    return _sync_synonyms(active_client, target_collection)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Initialize or verify Typesense collection schema and Khmer synonyms.",
    )
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="Delete and recreate the target collection before registering synonyms.",
    )
    parser.add_argument(
        "--collection",
        default=None,
        help="Optional collection name override (defaults to settings.TYPESENSE_COLLECTION).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = _parse_args(argv)
    ok = setup_typesense_collection(
        recreate=args.recreate,
        collection_name=args.collection,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
