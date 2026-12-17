from pydantic import BaseModel
from langchain_core.documents import Document
from uuid import UUID


class ChunkingResult(BaseModel):
    parents: dict[str, Document]
    children: list[Document]


class EmbeddedChunk(BaseModel):
    content: str
    metadata: dict
    embedding: list[float]

class IngestionResult(BaseModel):
    parents: dict[str, Document]
    embedded_chunks: list[EmbeddedChunk]

class PolicyVersionLookup(BaseModel):
    policy_version_id: UUID
    content_hash: str