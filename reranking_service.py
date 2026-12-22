from math import isfinite

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder

from retrieval_models import RetrievedParent, RerankedParent


class RerankingService:

    def __init__(self, model: "CrossEncoder"):
        self._model = model

    def rerank(
        self,
        question: str,
        parents: list[RetrievedParent],
    ) -> list[RerankedParent]:

        if not question.strip():
            raise ValueError("Question cannot be empty.")

        if not parents:
            return []

        scores = self._generate_scores(question, parents)

        return self._build_reranked_parents(parents, scores)

    def _generate_scores(
        self,
        question: str,
        parents: list[RetrievedParent],
    ) -> list[float]:

        pairs = [
            (question, parent.parent_content)
            for parent in parents
        ]

        predictions = self._model.predict(pairs)

        scores = [float(score) for score in predictions]

        if not all(isfinite(score) for score in scores):
            raise ValueError("Invalid reranking scores received.")

        return scores

    @staticmethod
    def _build_reranked_parents(
        parents: list[RetrievedParent],
        scores: list[float],
    ) -> list[RerankedParent]:

        reranked_parents = [
            RerankedParent(
                **parent.model_dump(),
                rerank_score=score,
            )
            for parent, score in zip(
                parents,
                scores,
                strict=True,
            )
        ]

        return sorted(
            reranked_parents,
            key=lambda parent: parent.rerank_score,
            reverse=True,
        )