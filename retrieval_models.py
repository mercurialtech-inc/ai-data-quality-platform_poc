from datetime import date
from uuid import UUID

from pydantic import BaseModel, Field


class RetrievedParent(BaseModel):
    policy_version_id: UUID
    policy_id: str
    document_version: str

    parent_id: UUID
    definition_id: str
    definition_name: str

    matched_chunk_id: UUID
    parent_content: str

    similarity_score: float = Field(ge=-1, le=1)

    source_file: str
    effective_from: date
    effective_to: date | None


class RerankedParent(RetrievedParent):
    rerank_score: float

class RetrievalResult(BaseModel):
    question: str
    business_date: date

    parents: list[RerankedParent | RetrievedParent]

    retrieved_count: int = Field(ge=0)
    selected_count: int = Field(ge=0)

    reranking_applied: bool
    embedding_model: str