from uuid import uuid4
from unittest.mock import Mock
from sqlalchemy.exc import IntegrityError

import pytest
from sqlalchemy import select, func
from langchain_core.documents import Document

from database import engine
from document_repository import PostgreSQLDocumentRepository
from document_chunker import DocumentChunker
from document_ingestion_service import DocumentIngestionService
from document_database_models import (
    PolicyVersionORM,
    DocumentParentORM,
    DocumentChunkORM
)
from hash_utils import calculate_content_hash
from datetime import date
from sqlalchemy import insert
from unittest.mock import patch


@pytest.fixture
def db_connection():

    if engine.url.database != "ai_dq_test":
        pytest.skip("Requires ai_dq_test database")

    with engine.connect() as connection:

        transaction = connection.begin()

        try:
            yield connection

        finally:
            if transaction.is_active:
                transaction.rollback()


@pytest.fixture
def sample_policy():

    document = Document(
        page_content=(
            "# Accounting Policy\n"
            "## Business Definitions\n"
            "### Gross Revenue\n"
            "Include completed payments.\n"
            "### Net Revenue\n"
            "Deduct processed refunds."
        ),
        metadata={
            "policy_id": f"TEST_{uuid4()}",
            "document_version": "V1",
            "document_name": "Accounting Policy",
            "document_type": "business_policy",
            "source_file": "test_policy.md",
            "evaluation_snapshot": "2026-11-20"
        }
    )

    chunker = DocumentChunker(
        definition_ids={
            "Gross Revenue": "GROSS_REV",
            "Net Revenue": "NET_REV"
        },
        chunk_size=500,
        chunk_overlap=0
    )

    embedding_service = Mock()
    embedding_service.model = "test-model"
    embedding_service.dimensions = 768
    embedding_service.embed.return_value = [0.25] * 768

    ingestion_service = DocumentIngestionService(
        chunker=chunker,
        embedding_service=embedding_service
    )

    result = ingestion_service.ingest(document)

    content_hash = calculate_content_hash(
        document.page_content
    )

    return document, result, content_hash


def test_store_policy(db_connection, sample_policy):

    repository = PostgreSQLDocumentRepository(
        db_connection
    )

    document, result, content_hash = sample_policy

    policy_version_id = repository.store_policy(
        document,
        result,
        content_hash
    )

    # Verify policy
    policy = db_connection.execute(
        select(
            PolicyVersionORM.policy_id,
            PolicyVersionORM.document_version,
            PolicyVersionORM.content_hash,
            PolicyVersionORM.approval_status,
            PolicyVersionORM.extra_metadata
        ).where(
            PolicyVersionORM.policy_version_id
            == policy_version_id
        )
    ).one()

    assert policy.policy_id == document.metadata["policy_id"]
    assert policy.document_version == "V1"
    assert policy.content_hash == content_hash
    assert policy.approval_status == "draft"

    assert policy[-1] == {
        "evaluation_snapshot": "2026-11-20"
    }

    # Verify parents
    parents = db_connection.execute(
        select(
            DocumentParentORM.parent_id,
            DocumentParentORM.definition_id
        ).where(
            DocumentParentORM.policy_version_id
            == policy_version_id
        )
    ).all()

    assert len(parents) == 2

    assert {p.definition_id for p in parents} == {
        "GROSS_REV",
        "NET_REV"
    }

    parent_ids = [p.parent_id for p in parents]

    # Verify chunks and vectors
    chunks = db_connection.execute(
        select(
            DocumentChunkORM.parent_id,
            DocumentChunkORM.content,
            DocumentChunkORM.embedding,
            DocumentChunkORM.embedding_model,
            DocumentChunkORM.embedding_input_hash
        ).where(
            DocumentChunkORM.parent_id.in_(parent_ids)
        )
    ).all()

    assert len(chunks) == 2

    assert {c.parent_id for c in chunks} == set(parent_ids)

    for chunk in chunks:

        assert len(chunk.embedding) == 768
        assert chunk.embedding_model == "test-model"

        assert chunk.embedding_input_hash == (
            calculate_content_hash(chunk.content)
        )

        assert list(chunk.embedding) == pytest.approx(
            [0.25] * 768
        )


def test_get_existing_policy(db_connection, sample_policy):

    repository = PostgreSQLDocumentRepository(
        db_connection
    )

    document, result, content_hash = sample_policy

    policy_version_id = repository.store_policy(
        document,
        result,
        content_hash
    )

    existing = repository.get_policy_version(
        document.metadata["policy_id"],
        document.metadata["document_version"]
    )

    assert existing is not None
    assert existing.policy_version_id == policy_version_id
    assert existing.content_hash == content_hash


def test_get_missing_policy(db_connection):

    repository = PostgreSQLDocumentRepository(
        db_connection
    )

    existing = repository.get_policy_version(
        f"MISSING_{uuid4()}",
        "V1"
    )

    assert existing is None

def test_duplicate_policy_rejected(
    db_connection,
    sample_policy
):

    repository = PostgreSQLDocumentRepository(
        db_connection
    )

    document, result, content_hash = sample_policy

    # First insertion succeeds
    policy_version_id = repository.store_policy(
        document,
        result,
        content_hash
    )

    # Create a savepoint for the expected failure
    db_connection.begin_nested()

    with pytest.raises(IntegrityError) as exc_info:

        repository.store_policy(
            document,
            result,
            content_hash
        )

    # PostgreSQL unique violation
    assert exc_info.value.orig.sqlstate == "23505"

    # Verify original record still exists
    existing = repository.get_policy_version(
        document.metadata["policy_id"],
        document.metadata["document_version"]
    )

    assert existing is not None
    assert existing.policy_version_id == policy_version_id

def test_rollback_when_chunk_insertion_fails(
    db_connection,
    sample_policy
):

    repository = PostgreSQLDocumentRepository(
        db_connection
    )

    document, result, content_hash = sample_policy

    # Capture original table counts
    tables = [
        PolicyVersionORM,
        DocumentParentORM,
        DocumentChunkORM
    ]

    before_counts = {
        table.__tablename__: db_connection.execute(
            select(func.count()).select_from(table)
        ).scalar_one()
        for table in tables
    }

    # Introduce an invalid foreign key in test data only
    result.embedded_chunks[0].metadata["parent_id"] = (
        str(uuid4())
    )

    db_connection.begin_nested()

    with pytest.raises(IntegrityError) as exc_info:

        repository.store_policy(
            document,
            result,
            content_hash
        )

    # PostgreSQL foreign key violation
    assert exc_info.value.orig.sqlstate == "23503"

    # Verify all three tables remain unchanged
    after_counts = {
        table.__tablename__: db_connection.execute(
            select(func.count()).select_from(table)
        ).scalar_one()
        for table in tables
    }

    assert before_counts == after_counts

    existing = repository.get_policy_version(
        document.metadata["policy_id"],
        document.metadata["document_version"]
    )

    assert existing is None

@pytest.fixture
def approval_setup(db_connection):

    repository = PostgreSQLDocumentRepository(db_connection)

    policy_id = f"TEST_APPROVAL_{uuid4()}"

    def create_draft(version):

        version_id = uuid4()

        statement = insert(PolicyVersionORM).values(
            policy_version_id=version_id,
            policy_id=policy_id,
            document_version=version,
            document_name="Test Accounting Policy",
            document_type="business_policy",
            source_file="test_policy.md",
            content_hash=calculate_content_hash(version),
            approval_status="draft"
        )

        db_connection.execute(statement)

        return version_id

    return repository, create_draft

def test_first_policy_approval(
    approval_setup,
    db_connection
):

    repository, create_draft = approval_setup

    version_id = create_draft("V1")

    result = repository.approve_policy(
        version_id,
        date(2026, 1, 1)
    )

    assert result.policy_version_id == version_id
    assert result.approval_status == "approved"
    assert result.effective_from == date(2026, 1, 1)
    assert result.effective_to is None

    status = db_connection.execute(
        select(PolicyVersionORM.approval_status)
        .where(
            PolicyVersionORM.policy_version_id == version_id
        )
    ).scalar_one()

    assert status == "approved"

def test_approval_closes_previous_version(
    approval_setup,
    db_connection
):

    repository, create_draft = approval_setup

    v1 = create_draft("V1")
    v2 = create_draft("V2")

    repository.approve_policy(v1, date(2026, 1, 1))

    result = repository.approve_policy(
        v2,
        date(2027, 1, 1)
    )

    previous = db_connection.execute(
        select(
            PolicyVersionORM.approval_status,
            PolicyVersionORM.effective_to
        ).where(
            PolicyVersionORM.policy_version_id == v1
        )
    ).one()

    assert previous.approval_status == "approved"
    assert previous.effective_to == date(2026, 12, 31)

    assert result.approval_status == "approved"
    assert result.effective_from == date(2027, 1, 1)
    assert result.effective_to is None

@pytest.mark.parametrize(
    "invalid_date",
    [
        date(2025, 12, 31),
        date(2026, 1, 1)
    ]
)
def test_invalid_approval_date(
    approval_setup,
    db_connection,
    invalid_date
):

    repository, create_draft = approval_setup

    v1 = create_draft("V1")
    v2 = create_draft("V2")

    repository.approve_policy(v1, date(2026, 1, 1))

    db_connection.begin_nested()

    with pytest.raises(ValueError, match="Effective date"):
        repository.approve_policy(v2, invalid_date)

    status = db_connection.execute(
        select(PolicyVersionORM.approval_status)
        .where(
            PolicyVersionORM.policy_version_id == v2
        )
    ).scalar_one()

    assert status == "draft"

def test_reject_draft(approval_setup, db_connection):

    repository, create_draft = approval_setup

    version_id = create_draft("V1")

    result = repository.reject_policy(version_id)

    assert result.policy_version_id == version_id
    assert result.approval_status == "rejected"
    assert result.effective_from is None
    assert result.effective_to is None

    status = db_connection.execute(
        select(PolicyVersionORM.approval_status)
        .where(
            PolicyVersionORM.policy_version_id == version_id
        )
    ).scalar_one()

    assert status == "rejected"

@pytest.mark.parametrize(
    "initial_action, next_action",
    [
        ("approve", "approve"),
        ("approve", "reject"),
        ("reject", "approve"),
        ("reject", "reject")
    ]
)
def test_invalid_policy_transitions(
    approval_setup,
    db_connection,
    initial_action,
    next_action
):

    repository, create_draft = approval_setup

    version_id = create_draft("V1")

    if initial_action == "approve":
        repository.approve_policy(
            version_id,
            date(2026, 1, 1)
        )
    else:
        repository.reject_policy(version_id)

    db_connection.begin_nested()

    with pytest.raises(ValueError):

        if next_action == "approve":
            repository.approve_policy(
                version_id,
                date(2027, 1, 1)
            )
        else:
            repository.reject_policy(version_id)

    status = db_connection.execute(
        select(PolicyVersionORM.approval_status)
        .where(
            PolicyVersionORM.policy_version_id == version_id
        )
    ).scalar_one()

    expected_status = (
        "approved" if initial_action == "approve"
        else "rejected"
    )

    assert status == expected_status

@pytest.mark.parametrize("action", ["approve", "reject"])
def test_missing_policy(
    approval_setup,
    db_connection,
    action
):

    repository, _ = approval_setup

    db_connection.begin_nested()

    with pytest.raises(ValueError):

        if action == "approve":
            repository.approve_policy(
                uuid4(),
                date(2026, 1, 1)
            )
        else:
            repository.reject_policy(uuid4())

def test_approval_transaction_rollback(
    approval_setup,
    db_connection
):

    repository, create_draft = approval_setup

    v1 = create_draft("V1")
    v2 = create_draft("V2")

    repository.approve_policy(v1, date(2026, 1, 1))

    db_connection.begin_nested()

    # Simulate failure after the previous version is flushed
    with patch(
        "document_repository.PolicyApprovalResult",
        side_effect=ValueError("Simulated validation failure")
    ):

        with pytest.raises(
            ValueError,
            match="Simulated validation failure"
        ):
            repository.approve_policy(
                v2,
                date(2027, 1, 1)
            )

    previous = db_connection.execute(
        select(
            PolicyVersionORM.approval_status,
            PolicyVersionORM.effective_to
        ).where(
            PolicyVersionORM.policy_version_id == v1
        )
    ).one()

    draft = db_connection.execute(
        select(
            PolicyVersionORM.approval_status,
            PolicyVersionORM.effective_from
        ).where(
            PolicyVersionORM.policy_version_id == v2
        )
    ).one()

    assert previous.approval_status == "approved"
    assert previous.effective_to is None

    assert draft.approval_status == "draft"
    assert draft.effective_from is None