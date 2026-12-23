from collections.abc import Sequence
from datetime import date
from math import isfinite

from sqlalchemy import Select, func, or_, select
from sqlalchemy.engine import Connection, Engine, RowMapping
from sqlalchemy.orm import Session

from document_database_models import (
    DocumentChunkORM as Chunk,
    DocumentParentORM as Parent,
    PolicyVersionORM as Policy,
)
from retrieval_models import RetrievedParent


class PostgreSQLRetrievalRepository:

    def __init__(
        self,
        engine: Engine | Connection,
        embedding_model: str,
        top_k: int = 3,
    ):
        if top_k < 1:
            raise ValueError("top_k must be positive.")

        if not embedding_model.strip():
            raise ValueError("An embedding model is required.")

        self._engine = engine
        self._embedding_model = embedding_model
        self._top_k = top_k

    def retrieve(
        self,
        query_embedding: list[float],
        business_date: date,
    ) -> list[RetrievedParent]:

        if len(query_embedding) != 768:
            raise ValueError("Expected a 768-dimensional query vector.")

        if not all(map(isfinite, query_embedding)) or not any(query_embedding):
            raise ValueError("The vector must be finite and nonzero.")

        statement = self._build_retrieval_query(
            query_embedding,
            business_date,
        )

        with Session(self._engine) as session:

            rows = session.execute(statement).mappings().all()

        return self._map_results(rows)

    def _build_retrieval_query(
        self,
        query_embedding: list[float],
        business_date: date,
    ) -> Select:

        # Step 1: Define cosine distance expression
        distance = Chunk.embedding.cosine_distance(query_embedding)

        # Step 2: Rank eligible children within each parent
        ranked = (
            select(
                Chunk.parent_id,
                Chunk.chunk_id.label("matched_chunk_id"),
                distance.label("distance"),

                func.row_number().over(
                    partition_by=Chunk.parent_id,
                    order_by=(
                        distance.asc(),
                        Chunk.chunk_id.asc(),
                    ),
                ).label("position"),
            )
            .select_from(Chunk)
            .join(
                Parent,
                Parent.parent_id == Chunk.parent_id,
            )
            .join(
                Policy,
                Policy.policy_version_id == Parent.policy_version_id,
            )
            .where(
                Policy.approval_status == "approved",
                Policy.effective_from <= business_date,
                or_(
                    Policy.effective_to.is_(None),
                    Policy.effective_to >= business_date,
                ),
                Chunk.embedding_model == self._embedding_model,
                distance <= 2.0,
            )
            .cte("ranked_chunks")
        )

        # Step 3: Retrieve complete parents and apply top_k
        return (
            select(
                Policy.policy_version_id,
                Policy.policy_id,
                Policy.document_version,

                Parent.parent_id,
                Parent.definition_id,
                Parent.definition_name,

                ranked.c.matched_chunk_id,

                Parent.content.label("parent_content"),

                (1.0 - ranked.c.distance).label("similarity_score"),

                Policy.source_file,
                Policy.effective_from,
                Policy.effective_to,
            )
            .select_from(ranked)
            .join(
                Parent,
                Parent.parent_id == ranked.c.parent_id,
            )
            .join(
                Policy,
                Policy.policy_version_id == Parent.policy_version_id,
            )
            .where(
                ranked.c.position == 1,
            )
            .order_by(
                ranked.c.distance.asc(),
                Parent.parent_id.asc(),
            )
            .limit(self._top_k)
        )

    @staticmethod
    def _map_results(
        rows: Sequence[RowMapping],
    ) -> list[RetrievedParent]:

        return [
            RetrievedParent.model_validate(row)
            for row in rows
        ]