from pydantic import BaseModel
from langchain_core.documents import Document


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