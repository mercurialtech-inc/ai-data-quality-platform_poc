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
