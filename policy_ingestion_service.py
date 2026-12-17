from uuid import UUID
from langchain_core.documents import Document

from document_ingestion_service import DocumentIngestionService
from document_repository import PostgreSQLDocumentRepository
from hash_utils import calculate_content_hash


class PolicyIngestionService:

    def __init__(self, ingestion_service: DocumentIngestionService, repository: PostgreSQLDocumentRepository):
        self.ingestion_service = ingestion_service
        self.repository = repository

    def ingest(self, document: Document) -> UUID:

        document_metadata = document.metadata
        document_hash = calculate_content_hash(document.page_content)
        policy_version = self.repository.get_policy_version(document_metadata["policy_id"],document_metadata["document_version"])

        if policy_version is not None:

            if policy_version.content_hash == document_hash:
                return policy_version.policy_version_id

            raise ValueError(
                f"Policy '{document.metadata['policy_id']}' "
                f"version '{document.metadata['document_version']}' "
                "already exists with different content."
            )

        document_ingested = self.ingestion_service.ingest(document)

        stored_policy_id = self.repository.store_policy(document, document_ingested, document_hash)

        return stored_policy_id


if __name__ == "__main__":

    from google import genai
    from database import engine
    from document_chunker import DocumentChunker
    from embedding_service import EmbeddingService

    # 1. Create test document
    document = Document(
        page_content=(
            "# Accounting Policy\n"
            "## Business Definitions\n"
            "### Gross Revenue\n"
            "Gross Revenue includes successfully completed payments.\n"
            "Failed and cancelled payments are excluded.\n"
            "### Net Revenue\n"
            "Net Revenue equals Gross Revenue less processed refunds.\n"
            "Pending refunds are excluded."
        ),
        metadata={
            "policy_id": "LAUNDRY_RECON",
            "document_version": "V3",
            "document_name": "Accounting Policy",
            "document_type": "business_policy",
            "source_file": "test_policy.md",
            "evaluation_snapshot": "2026-11-20",
        }
    )

    # 2. Create chunker
    chunker = DocumentChunker(
        definition_ids={
            "Gross Revenue": "GROSS_REV",
            "Net Revenue": "NET_REV",
        },
        chunk_size=80,
        chunk_overlap=0,
    )

    # 3. Create Gemini client
    client = genai.Client()

    # 4. Create embedding service
    embedding_service = EmbeddingService(
        client=client,
        model="gemini-embedding-2",
        dimensions=768,
    )

    # 5. Create document ingestion service
    ingestion_service = DocumentIngestionService(
        chunker=chunker,
        embedding_service=embedding_service,
    )

    # 6. Create PostgreSQL repository
    repository = PostgreSQLDocumentRepository(
        engine=engine
    )

    # 7. Create policy ingestion orchestrator
    policy_service = PolicyIngestionService(
        ingestion_service=ingestion_service,
        repository=repository,
    )

    # 8. Execute ingestion
    policy_version_id = policy_service.ingest(document)

    print("Policy Version ID:", policy_version_id)