from document_chunker import DocumentChunker
from embedding_service import EmbeddingService
from langchain_core.documents import Document
from document_ingestion_models import EmbeddedChunk, IngestionResult

class DocumentIngestionService:

    def __init__(self, chunker: DocumentChunker, embedding_service: EmbeddingService):
        self.chunker = chunker
        self.embedding_service = embedding_service

    def ingest(self, document: Document) -> IngestionResult:

        embedded_chunks = []

        chunking_result = self.chunker.chunk(document)

        for child_chunk in chunking_result.children:

            vector = self.embedding_service.embed(
                child_chunk.page_content
            )

            embedded_chunks.append(
                EmbeddedChunk(
                    content=child_chunk.page_content,
                    metadata={
                        **child_chunk.metadata,
                        "embedding_model": self.embedding_service.model,
                        "embedding_dimensions": self.embedding_service.dimensions,
                    },
                    embedding=vector,
                )
            )

        return IngestionResult(
            parents=chunking_result.parents,
            embedded_chunks=embedded_chunks,
        )

if __name__ == "__main__":

    from google import genai

    # 1. Create a test document
    document = Document(
        page_content="""
                        # Accounting Policy

                        ## Business Definitions

                        ### Gross Revenue
                        Gross Revenue includes successfully completed payments.
                        Failed and cancelled payments are excluded.

                        ### Net Revenue
                        Net Revenue equals Gross Revenue less processed refunds.
                        Pending refunds are excluded.
                    """,
        metadata={
            "policy_id": "LAUNDRY_RECON",
            "document_version": "V3",
            "document_name": "Accounting Policy",
            "document_type": "business_policy",
            "source_file": "test_policy.md",
            "evaluation_snapshot": "2026-11-20",
        }
    )

    # 2. Define the KPI mappings
    definition_ids = {
        "Gross Revenue": "GROSS_REV",
        "Net Revenue": "NET_REV",
    }

    # 3. Instantiate the chunker
    chunker = DocumentChunker(
        definition_ids=definition_ids,
        chunk_size=80,
        chunk_overlap=0,
    )

    # 4. Instantiate the embedding service
    client = genai.Client()

    embedding_service = EmbeddingService(
        client=client,
        model="gemini-embedding-2",
        dimensions=768,
    )

    # 5. Instantiate the ingestion service
    ingestion_service = DocumentIngestionService(
        chunker=chunker,
        embedding_service=embedding_service,
    )

    # 6. Execute ingestion
    result = ingestion_service.ingest(document)

    print(result)

