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
