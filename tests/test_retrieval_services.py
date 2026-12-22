import json
import logging
from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import pytest

from logging_config import JSONFormatter
from reranking_service import RerankingService
from retrieval_models import RetrievedParent, RerankedParent
from retrieval_service import RetrievalService


DAY = date(2026, 11, 20)
QUESTION = "How are refunds handled?"


@pytest.fixture
def parents():
    version = uuid4()
    return [
        RetrievedParent(
            policy_version_id=version,
            policy_id="TEST",
            document_version="V3",
            parent_id=uuid4(),
            definition_id=name,
            definition_name=name,
            matched_chunk_id=uuid4(),
            parent_content=f"Definition of {name}",
            similarity_score=score,
            source_file="test.md",
            effective_from=DAY,
            effective_to=None,
        )
        for name, score in [("A", 0.9), ("B", 0.8), ("C", 0.7)]
    ]


@pytest.fixture
def components(parents):
    embedding, repo, model = Mock(), Mock(), Mock()
    embedding.model = "test-model"
    embedding.embed.return_value = [0.1] * 768
    repo.retrieve.return_value = parents
    model.predict.return_value = [-1, 2, 2]
    return embedding, repo, model


def test_rerank_preserves_fields_and_ties(parents, components):
    _, _, model = components
    original = [p.model_dump() for p in parents]
    rows = RerankingService(model).rerank(QUESTION, parents)
    model.predict.assert_called_once_with([
        (QUESTION, p.parent_content) for p in parents
    ])
    assert [p.model_dump() for p in parents] == original
    assert rows == [
        RerankedParent(**original[i], rerank_score=score)
        for i, score in [(1, 2), (2, 2), (0, -1)]
    ]


@pytest.mark.parametrize("scores", [
    [1, 2], [1, 2, 3, 4], [1, 2, float("nan")], [1, 2, float("inf")]
])
def test_invalid_predictions(scores, parents):
    model = Mock()
    model.predict.return_value = scores
    with pytest.raises(ValueError):
        RerankingService(model).rerank(QUESTION, parents)


def test_reranker_skips_invalid_or_empty_input(parents):
    model = Mock()
    service = RerankingService(model)
    assert service.rerank(QUESTION, []) == []
    with pytest.raises(ValueError):
        service.rerank(" ", parents)
    model.predict.assert_not_called()


@pytest.mark.parametrize("enabled", [True, False])
def test_selection_and_logging(enabled, components, caplog):
    embedding, repo, model = components
    reranker = RerankingService(model) if enabled else None
    service = RetrievalService(embedding, repo, reranker, top_n=2)

    with caplog.at_level(logging.INFO, logger="retrieval_service"):
        result = service.retrieve(QUESTION, DAY)

    embedding.embed.assert_called_once_with(QUESTION)
    repo.retrieve.assert_called_once_with(embedding.embed.return_value, DAY)
    assert result.question == QUESTION
    assert result.business_date == DAY
    assert result.embedding_model == embedding.model
    assert (result.retrieved_count, result.selected_count) == (3, 2)
    assert result.reranking_applied is enabled
    rows = json.loads(result.model_dump_json())["parents"]
    assert [p["definition_id"] for p in rows] == (
        ["B", "C"] if enabled else ["A", "B"]
    )
    if enabled:
        assert [p["rerank_score"] for p in rows] == [2, 2]
    else:
        assert all("rerank_score" not in p for p in rows)
        model.predict.assert_not_called()

    log = json.loads(JSONFormatter().format(caplog.records[-1]))
    assert log["event"] == "retrieval_completed"
    assert log["reranking_applied"] is enabled
    assert log["retrieved_count"] == 3
    assert log["selected_count"] == 2
    for key in ("latency_ms", "embedding_latency_ms", "retrieval_latency_ms"):
        assert log[key] >= 0
    assert (log["reranking_latency_ms"] is not None) == enabled


@pytest.mark.parametrize("count", [0, 1])
def test_fewer_than_top_n(count, components, parents):
    embedding, repo, model = components
    repo.retrieve.return_value = parents[:count]
    model.predict.return_value = [1] * count
    service = RetrievalService(embedding, repo, RerankingService(model))
    result = service.retrieve(QUESTION, DAY)
    assert len(result.parents) == result.selected_count == count
    assert result.reranking_applied == bool(count)
    assert model.predict.call_count == count


def test_invalid_request(components):
    embedding, repo, _ = components
    with pytest.raises(ValueError):
        RetrievalService(embedding, repo, top_n=0)
    with pytest.raises(ValueError):
        RetrievalService(embedding, repo).retrieve("  ", DAY)
    embedding.embed.assert_not_called()
    repo.retrieve.assert_not_called()


@pytest.mark.parametrize("stage", ["embedding", "retrieval", "reranking"])
def test_failure_propagates_and_logs_stage(stage, components, caplog):
    embedding, repo, model = components
    calls = {
        "embedding": embedding.embed,
        "retrieval": repo.retrieve,
        "reranking": model.predict,
    }
    error = RuntimeError("test failure")
    calls[stage].side_effect = error
    service = RetrievalService(embedding, repo, RerankingService(model))
    with pytest.raises(RuntimeError) as caught:
        service.retrieve(QUESTION, DAY)
    assert caught.value is error
    if stage == "embedding":
        repo.retrieve.assert_not_called()
    if stage != "reranking":
        model.predict.assert_not_called()
    log = json.loads(JSONFormatter().format(caplog.records[-1]))
    assert log["event"] == "retrieval_failed"
    assert log["failed_stage"] == stage
    assert log["exception_type"] == "RuntimeError"

