from __future__ import annotations

import logging
from datetime import date
from time import perf_counter
from typing import TYPE_CHECKING

from embedding_service import EmbeddingService
from retrieval_models import RetrievalResult
from retrieval_repository import PostgreSQLRetrievalRepository

if TYPE_CHECKING:
    from reranking_service import RerankingService


logger = logging.getLogger(__name__)


class RetrievalService:

    def __init__(
        self,
        embedding_service: EmbeddingService,
        repository: PostgreSQLRetrievalRepository,
        reranking_service: RerankingService | None = None,
        top_n: int = 2,
    ):

        if top_n < 1:
            raise ValueError("top_n must be positive.")

        self._embedding_service = embedding_service
        self._repository = repository
        self._reranking_service = reranking_service
        self._top_n = top_n

    def retrieve(
        self,
        question: str,
        business_date: date,
    ) -> RetrievalResult:

        start = perf_counter()
        stage = "validation"

        metrics = {
            "model": self._embedding_service.model,
            "reranking_applied": False,
            "reranking_latency_ms": None,
        }

        try:

            if not question.strip():
                raise ValueError("Question cannot be empty.")

            # 1. Generate embedding

            stage = "embedding"
            tick = perf_counter()

            vector = self._embedding_service.embed(question)

            metrics["embedding_latency_ms"] = (
                perf_counter() - tick
            ) * 1000

            # 2. Retrieve candidate parents

            stage = "retrieval"
            tick = perf_counter()

            parents = self._repository.retrieve(
                vector,
                business_date,
            )

            metrics["retrieval_latency_ms"] = (
                perf_counter() - tick
            ) * 1000

            metrics["retrieved_count"] = len(parents)

            # 3. Optional reranking

            ranked = parents

            if parents and self._reranking_service is not None:

                stage = "reranking"
                tick = perf_counter()

                ranked = self._reranking_service.rerank(
                    question,
                    parents,
                )

                metrics["reranking_latency_ms"] = (
                    perf_counter() - tick
                ) * 1000

                metrics["reranking_applied"] = True

            # 4. Select top N parents

            stage = "selection"

            selected = ranked[:self._top_n]

            # 5. Build application-level response

            result = RetrievalResult(
                question=question,
                business_date=business_date,
                parents=selected,
                retrieved_count=len(parents),
                selected_count=len(selected),
                reranking_applied=metrics["reranking_applied"],
                embedding_model=self._embedding_service.model,
            )

        except Exception as exc:

            logger.error(
                "retrieval_failed",
                extra={
                    **metrics,
                    "status": "failed",
                    "failed_stage": stage,
                    "exception_type": type(exc).__name__,
                    "latency_ms": (
                        perf_counter() - start
                    ) * 1000,
                },
            )

            raise

        # 6. Log successful execution

        logger.info(
            "retrieval_completed",
            extra={
                **metrics,
                "status": "success",
                "selected_count": result.selected_count,
                "latency_ms": (
                    perf_counter() - start
                ) * 1000,
            },
        )

        return result