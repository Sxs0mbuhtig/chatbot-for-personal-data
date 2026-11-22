# app/repositories/lexicon_repository.py
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional

class LexiconRepositoryInterface(ABC):
    """Abstract boundary contract for lexical search and persistence operations."""

    @abstractmethod
    async def search_entries(
        self,
        query: str,
        search_fields: List[str],
        options: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    async def upsert_entry(self, document: Dict[str, Any]) -> bool:
        pass


class TypesenseLexiconRepository(LexiconRepositoryInterface):
    """Concrete production repository adapter utilizing the Typesense client protocol."""

    def __init__(self, client, collection_name: str = "omnisense_lexicon"):
        self.client = client
        self.collection_name = collection_name

    async def search_entries(
        self,
        query: str,
        search_fields: List[str],
        options: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        params = {
            "q": query,
            "query_by": ",".join(search_fields)
        }
        if options:
            params.update(options)
        try:
            response = self.client.collections[self.collection_name].documents.search(params)
            return [hit["document"] for hit in response.get("hits", [])]
        except Exception:
            return []

    async def upsert_entry(self, document: Dict[str, Any]) -> bool:
        try:
            self.client.collections[self.collection_name].documents.upsert(document)
            return True
        except Exception:
            return False


class MockLexiconRepository(LexiconRepositoryInterface):
    """Deterministic mock repository implementation for high-speed, isolated unit testing."""

    def __init__(self, initial_data: Optional[List[Dict[str, Any]]] = None):
        self.store = initial_data or []

    async def search_entries(
        self,
        query: str,
        search_fields: List[str],
        options: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        results = []
        q_lower = query.lower()
        for doc in self.store:
            match = False
            for field in search_fields:
                val = doc.get(field)
                if isinstance(val, str) and q_lower in val.lower():
                    match = True
                    break
                elif isinstance(val, list) and any(q_lower in item.lower() for item in val if isinstance(item, str)):
                    match = True
                    break
            if match:
                results.append(doc)
        return results

    async def upsert_entry(self, document: Dict[str, Any]) -> bool:
        doc_id = document.get("id")
        for i, existing in enumerate(self.store):
            if existing.get("id") == doc_id:
                self.store[i] = document
                return True
        self.store.append(document)
        return True
