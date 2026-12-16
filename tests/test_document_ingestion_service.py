from unittest.mock import call, create_autospec

import pytest
from langchain_core.documents import Document

from document_chunker import DocumentChunker
from document_ingestion_models import (
    ChunkingResult,
    EmbeddedChunk,
    IngestionResult,
)
from document_ingestion_service import DocumentIngestionService
from embedding_service import EmbeddingService


# Successful orchestration
def test_ingest_preserves_parents_and_pairs_each_child_with_its_vector():

    # 1. Create source document
    source = Document(
        page_content=(
            "### Net Revenue\n"
            "Deduct processed refunds. Exclude pending refunds."
        )
    )

    # 2. Create parent document
    parent = Document(
        page_content=source.page_content,
        metadata={"parent_id": "P001"},
    )

    # 3. Create child documents
    children = [
        Document(
            page_content="Deduct processed refunds.",
            metadata={
                "parent_id": "P001",
                "chunk_id": "C001",
            },
        ),
        Document(
            page_content="Exclude pending refunds.",
            metadata={
                "parent_id": "P001",
                "chunk_id": "C002",
            },
        ),
    ]

    # 4. Create mock embedding vectors
    vectors = [
        [0.1, 0.2, 0.3],
        [0.4, 0.5, 0.6],
    ]

    # 5. Mock document chunker
    chunker = create_autospec(
        DocumentChunker,
        instance=True,
    )

    chunker.chunk.return_value = ChunkingResult(
        parents={"NET_REV": parent},
        children=children,
    )

    # 6. Mock embedding service
    embedder = create_autospec(
        EmbeddingService,
        instance=True,
    )

    embedder.model = "test-model"
    embedder.dimensions = 3
    embedder.embed.side_effect = vectors

    # 7. Prepare expected output
    expected = IngestionResult(
        parents={
            "NET_REV": parent.model_copy(deep=True)
        },
        embedded_chunks=[
            EmbeddedChunk(
                content=child.page_content,
                metadata={
                        **child.metadata,
                        "embedding_model": "test-model",
                        "embedding_dimensions": 3,
                },
                embedding=vector,
            )
            for child, vector in zip(
                children,
                vectors,
                strict=True,
            )
        ],
    )

    # 8. Execute actual ingestion service
    service = DocumentIngestionService(
        chunker,
        embedder,
    )

    result = service.ingest(source)

    # 9. Verify dependency interactions
    chunker.chunk.assert_called_once_with(source)

    assert embedder.embed.call_args_list == [
        call("Deduct processed refunds."),
        call("Exclude pending refunds."),
    ]

    # 10. Verify output
    assert isinstance(result, IngestionResult)
    assert result.parents == expected.parents
    assert result.embedded_chunks == expected.embedded_chunks


# Chunking failure should prevent embedding
def test_chunker_error_prevents_embedding():

    chunker = create_autospec(
        DocumentChunker,
        instance=True,
    )

    embedder = create_autospec(
        EmbeddingService,
        instance=True,
    )

    source = Document(
        page_content="Invalid input"
    )

    chunker.chunk.side_effect = ValueError(
        "Missing policy_id"
    )

    service = DocumentIngestionService(
        chunker,
        embedder,
    )

    with pytest.raises(ValueError, match="Missing policy_id"):
        service.ingest(source)

    chunker.chunk.assert_called_once_with(source)

    embedder.embed.assert_not_called()


# Embedding failures at different processing positions
@pytest.mark.parametrize("failed_index", [0, 1, 2])
def test_embedding_failure_stops_ingestion_without_partial_result(
    failed_index,
):

    source = Document(
        page_content="First. Second. Third."
    )

    children = [
        Document(page_content=s)
        for s in ("First.", "Second.", "Third.")
    ]

    chunker = create_autospec(
        DocumentChunker,
        instance=True,
    )

    chunker.chunk.return_value = ChunkingResult(
        parents={"NET_REV": source},
        children=children,
    )

    embedder = create_autospec(
        EmbeddingService,
        instance=True,
    )

    # Fail on the first, second or third embedding call
    embedder.model = "test-model"
    embedder.dimensions = 2

    embedder.embed.side_effect = (
        [[0.1, 0.2]] * failed_index
        + [TimeoutError("timeout")]
    )

    service = DocumentIngestionService(
        chunker,
        embedder,
    )

    with pytest.raises(TimeoutError, match="timeout"):
        service.ingest(source)

    # Verify processing stops after the failed call
    assert embedder.embed.call_args_list == [
        call(child.page_content)
        for child in children[:failed_index + 1]
    ]