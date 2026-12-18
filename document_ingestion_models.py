from pydantic import BaseModel
from langchain_core.documents import Document
from uuid import UUID
from datetime import date
from typing import Literal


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

class PolicyApprovalResult(BaseModel):
    policy_version_id: UUID
    approval_status: Literal["approved", "rejected"]
    effective_from: date | None
    effective_to: date | None