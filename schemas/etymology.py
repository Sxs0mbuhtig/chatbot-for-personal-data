from pydantic import BaseModel, ConfigDict


class EtymologicalRootCreate(BaseModel):
    lemma_original: str
    transliteration: str
    language_code: str
    gloss_definition: str | None = None


class EtymologicalRootResponse(BaseModel):
    id: int
    lemma_original: str
    transliteration: str
    language_code: str
    gloss_definition: str | None = None

    model_config = ConfigDict(from_attributes=True)


class EtymologyEdgeCreate(BaseModel):
    source_root_id: int
    target_lexicon_id: int
    relation_type: str = "borrowing"
    notes: str | None = None


class LineageNode(BaseModel):
    depth: int
    relation: str
    root_id: int
    lemma_original: str
    transliteration: str
    language_code: str
    gloss_definition: str | None = None


class EtymologyLineageResponse(BaseModel):
    lexicon_id: int
    direction: str
    lineage_depth: int
    nodes: list[LineageNode]
