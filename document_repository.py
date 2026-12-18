from sqlalchemy import select, update
from sqlalchemy.engine import Engine, Connection
from sqlalchemy.orm import Session
from datetime import date, timedelta

from document_database_models import PolicyVersionORM, DocumentParentORM, DocumentChunkORM
from document_ingestion_models import PolicyVersionLookup, EmbeddedChunk, IngestionResult, PolicyApprovalResult
from uuid import UUID, uuid5, NAMESPACE_URL
from langchain_core.documents import Document
from hash_utils import calculate_content_hash


class PostgreSQLDocumentRepository:

    def __init__(self, engine: Engine | Connection):
        self._engine = engine

    def _generate_policy_version_id(self, policy_id: str, document_version: str) -> UUID:
        return uuid5(
            NAMESPACE_URL,
            f"policy_version:{policy_id}:{document_version}"
        )

    def get_policy_version(self, policy_id: str, document_version: str) -> PolicyVersionLookup | None:

        with Session(self._engine) as session:
            statement = select(
                    PolicyVersionORM.policy_version_id,
                    PolicyVersionORM.content_hash
                ).where(
                    PolicyVersionORM.policy_id == policy_id,
                    PolicyVersionORM.document_version == document_version
                )

            record = session.execute(statement).one_or_none()

            if record is None:
                return None

            return PolicyVersionLookup(
                policy_version_id=record.policy_version_id,
                content_hash=record.content_hash
            )

    def _build_policy_version(self, document: Document, content_hash: str, policy_version_id: UUID) -> PolicyVersionORM:

        policy_metadata = document.metadata

        dedicated_fields = {
                    "policy_id",
                    "document_version",
                    "document_name",
                    "document_type",
                    "source_file"
                }

        extra_metadata = {
            key: value
            for key, value in policy_metadata.items()
            if key not in dedicated_fields
        }

        policy = PolicyVersionORM(
                policy_version_id=policy_version_id,
                policy_id=policy_metadata["policy_id"],
                document_version=policy_metadata["document_version"],
                document_name=policy_metadata["document_name"],
                document_type=policy_metadata["document_type"],
                source_file=policy_metadata["source_file"],
                content_hash=content_hash,
                extra_metadata=extra_metadata
        )

        return policy

    def _build_parents(self, parents: dict[str, Document], policy_version_id: UUID) -> list[DocumentParentORM]:

        parent_records = []

        excluded_fields = {
            "policy_id",
            "document_version",
            "document_name",
            "document_type",
            "source_file",
            "document",
            "section",
            "definition",
            "definition_id",
            "logical_definition_id",
            "parent_id"
        }

        for parent in parents.values():

            metadata = parent.metadata

            extra_metadata = {
                key: value
                for key, value in metadata.items()
                if key not in excluded_fields
            }

            parent_record = DocumentParentORM(
                parent_id=UUID(metadata["parent_id"]),
                policy_version_id=policy_version_id,
                logical_definition_id=UUID(
                    metadata["logical_definition_id"]
                ),
                definition_id=metadata["definition_id"],
                definition_name=metadata["definition"],
                section=metadata.get("section"),
                content=parent.page_content,
                content_hash=calculate_content_hash(
                    parent.page_content
                ),
                extra_metadata=extra_metadata
            )

            parent_records.append(parent_record)

        return parent_records

    def _build_chunks(self, embedded_chunks: list[EmbeddedChunk]) -> list[DocumentChunkORM]:

        chunk_records = []

        excluded_fields = {
            "policy_id",
            "document_version",
            "document_name",
            "document_type",
            "source_file",
            "document",
            "section",
            "definition",
            "definition_id",
            "logical_definition_id",
            "parent_id",
            "chunk_id",
            "chunk_index",
            "estimated_tokens",
            "embedding_input_hash",
            "embedding_model"
        }

        for chunk in embedded_chunks:

            metadata = chunk.metadata

            extra_metadata = {
                key: value
                for key, value in metadata.items()
                if key not in excluded_fields
            }

            chunk_record = DocumentChunkORM(
                chunk_id=UUID(metadata["chunk_id"]),
                parent_id=UUID(metadata["parent_id"]),
                chunk_index=metadata["chunk_index"],
                content=chunk.content,
                embedding=chunk.embedding,
                embedding_input_hash=metadata["embedding_input_hash"],
                embedding_model=metadata["embedding_model"],
                estimated_tokens=metadata["estimated_tokens"],
                extra_metadata=extra_metadata
            )

            chunk_records.append(chunk_record)

        return chunk_records

    def store_policy(self, document: Document, result: IngestionResult, content_hash: str) -> UUID:

        document_metadata = document.metadata

        policy_version_uuid = self._generate_policy_version_id(document_metadata["policy_id"], document_metadata["document_version"])

        document_policy = self._build_policy_version(document, content_hash, policy_version_uuid)

        document_parents = self._build_parents(result.parents, policy_version_uuid)

        document_chunks = self._build_chunks(result.embedded_chunks)

        with Session(self._engine) as session:

            with session.begin():

                session.add(document_policy)
                session.flush()

                session.add_all(document_parents)
                session.flush()

                session.add_all(document_chunks)

        return policy_version_uuid

    def reject_policy(self, policy_version_id: UUID) -> PolicyApprovalResult:

        with Session(self._engine) as session:

            with session.begin():

                statement = (
                    update(PolicyVersionORM)
                    .where(
                        PolicyVersionORM.policy_version_id == policy_version_id,
                        PolicyVersionORM.approval_status == "draft"
                    )
                    .values(
                        approval_status="rejected",
                    )
                    .returning(
                        PolicyVersionORM.policy_version_id,
                        PolicyVersionORM.approval_status,
                        PolicyVersionORM.effective_from,
                        PolicyVersionORM.effective_to
                    )
                )

                record = session.execute(
                    statement
                ).one_or_none()

                if record is None:
                    raise ValueError(
                        "No draft record found for the policy."
                    )

                result = PolicyApprovalResult(
                policy_version_id = record.policy_version_id,
                approval_status = record.approval_status,
                effective_from = record.effective_from,
                effective_to = record.effective_to
                )

        return result

    def approve_policy(self, policy_version_id: UUID, effective_from: date) -> PolicyApprovalResult:

        with Session(self._engine) as session:
            with session.begin():

                statement = (
                    select(PolicyVersionORM)
                    .where(PolicyVersionORM.policy_version_id == policy_version_id)
                    .with_for_update()
                )

                draft = session.execute(
                    statement
                ).scalar_one_or_none()

                if draft is None or draft.approval_status != "draft":
                    raise ValueError("Policy version does not exist or is not in draft status")

                statement = (
                    select(PolicyVersionORM)
                    .where(
                        PolicyVersionORM.policy_id == draft.policy_id,
                        PolicyVersionORM.approval_status == "approved"
                        )
                    .order_by(PolicyVersionORM.effective_from.desc())
                    .limit(1)
                    .with_for_update()
                )

                previous = session.execute(
                    statement
                ).scalar_one_or_none()

                if previous is not None:

                    if effective_from <= previous.effective_from:
                        raise ValueError(
                            "Effective date must be after the previous "
                            "approved version's start date."
                        )

                    if (
                        previous.effective_to is not None
                        and effective_from <= previous.effective_to
                    ):
                        raise ValueError(
                            "Effective date overlaps with an existing "
                            "approved policy."
                        )

                    if previous.effective_to is None:

                        previous.effective_to = effective_from - timedelta(days=1)

                        session.flush()

                draft.approval_status = "approved"
                draft.effective_from = effective_from
                draft.effective_to = None

                result = PolicyApprovalResult(
                    policy_version_id = draft.policy_version_id,
                    approval_status = draft.approval_status,
                    effective_from = draft.effective_from,
                    effective_to = draft.effective_to
                )

            return result