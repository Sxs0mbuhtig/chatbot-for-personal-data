# app/repositories/lexicon_repository.py
from abc import ABC
from typing import Any


class LexiconRepositoryInterface(ABC):
    """Abstract boundary contract for lexical search and persistence operations."""


class TypesenseLexiconRepository(LexiconRepositoryInterface):
    """Concrete production repository adapter utilizing the Typesense client protocol."""

    def __init__(self, client, collection_name: str = "omnisense_lexicon"):
        self.client = client
        self.collection_name = collection_name


class MockLexiconRepository(LexiconRepositoryInterface):
    """Deterministic mock repository implementation for high-speed, isolated unit testing."""

    def __init__(self, initial_data: list[dict[str, Any]] | None = None):
        self.store = list(initial_data) if initial_data is not None else []

    async def search_repository_entries(
        self,
        query: str,
        search_fields: list[str],
        options: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        results = []
        q_lower = query.lower()
        for doc in self.store:
            match = False
            for field in search_fields:
                val = doc.get(field)
                if (
                    isinstance(val, str)
                    and q_lower in val.lower()
                    or isinstance(val, list)
                    and any(
                        q_lower in item.lower() for item in val if isinstance(item, str)
                    )
                ):
                    match = True
                    break
            if match:
                results.append(doc)
        return results

    async def search_entries(
        self,
        query: str,
        search_fields: list[str] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        return await self.search_repository_entries(
            query, search_fields or ["headword", "definition"], options
        )

    async def upsert_repository_entry(self, document: dict[str, Any]) -> bool:
        doc_id = document.get("id")
        for i, existing in enumerate(self.store):
            if existing.get("id") == doc_id:
                self.store[i] = document
                return True
        self.store.append(document)
        return True
