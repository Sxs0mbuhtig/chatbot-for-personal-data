from pydantic import BaseModel, ConfigDict
from typing import Optional, List


class EtymologicalRootCreate(BaseModel):
    lemma_original: str
    transliteration: str
    language_code: str
    gloss_definition: Optional[str] = None


class EtymologicalRootResponse(BaseModel):
    id: int
    lemma_original: str
    transliteration: str
    language_code: str
    gloss_definition: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class EtymologyEdgeCreate(BaseModel):
    source_root_id: int
    target_lexicon_id: int
    relation_type: str = "borrowing"
    notes: Optional[str] = None


class LineageNode(BaseModel):
    depth: int
    relation: str
    root_id: int
    lemma_original: str
    transliteration: str
    language_code: str
    gloss_definition: Optional[str] = None


class EtymologyLineageResponse(BaseModel):
    lexicon_id: int
    direction: str
    lineage_depth: int
    nodes: List[LineageNode]
