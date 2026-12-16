from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from langchain_core.documents import Document

from document_chunker import DocumentChunker
from document_ingestion_models import IngestionResult
from document_ingestion_service import DocumentIngestionService
from embedding_service import EmbeddingService


# Generate deterministic test vectors
def vector_for(text):
    return [
        byte / 255
        for byte in sha256(text.encode()).digest()[:3]
    ]


# Simulate Gemini SDK response
def fake_response(*, contents, model, config):

    assert model == "test-model"
    assert config.output_dimensionality == 3

    return SimpleNamespace(
        embeddings=[
            SimpleNamespace(
                values=vector_for(contents)
            )
        ]
    )


@pytest.mark.parametrize("size", [16, 80])
def test_real_chunking_and_embedding_adapter(size):

    # 1. Create a real document
    doc = Document(
        page_content=(
            "# Policy\n"
            "## KPIs\n"
            "### Gross Revenue\n"
            "Include completed payments.\n"
            "### Net Revenue\n"
            "Deduct processed refunds. "
            "Pending refunds are excluded. "
            "A refund-only day can have negative Net Revenue."
        ),
        metadata={
            "policy_id": "REVENUE",
            "document_version": "V3",
        },
    )

    # 2. Mock only the external Gemini API
    client = Mock()

    api = client.models.embed_content
    api.side_effect = fake_response

    # 3. Instantiate real application services
    chunker = DocumentChunker(
        definition_ids={
            "Gross Revenue": "GROSS_REV",
            "Net Revenue": "NET_REV",
        },
        chunk_size=size,
    )

    embedding_service = EmbeddingService(
        client=client,
        model="test-model",
        dimensions=3,
    )

    service = DocumentIngestionService(
        chunker=chunker,
        embedding_service=embedding_service,
    )

    # 4. Generate expected chunking result
    expected = chunker.chunk(doc)

    # 5. Execute actual ingestion
    result = service.ingest(doc)

    # 6. Validate output contract
    assert isinstance(result, IngestionResult)

    assert result.parents == expected.parents

    assert set(result.parents) == {
        "GROSS_REV",
        "NET_REV",
    }

    assert (
        len(result.embedded_chunks)
        == len(expected.children)
        == api.call_count
    )

    # 7. Verify different chunk sizes
    if size == 16:
        assert len(result.embedded_chunks) > 2
    else:
        assert len(result.embedded_chunks) == 2

    # 8. Verify content, metadata and vector relationships
    for child, embedded in zip(
        expected.children,
        result.embedded_chunks,
        strict=True,
    ):

        assert embedded.content == child.page_content

        assert embedded.metadata == {
            **child.metadata,
            "embedding_model": "test-model",
            "embedding_dimensions": 3,
        }

        assert embedded.embedding == vector_for(
            child.page_content
        )

        parent = result.parents[
            embedded.metadata["definition_id"]
        ]

        assert (
            embedded.metadata["parent_id"]
            == parent.metadata["parent_id"]
        )