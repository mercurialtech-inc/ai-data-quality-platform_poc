from hashlib import sha256
from unittest.mock import Mock
from uuid import uuid4

import pytest
from langchain_core.documents import Document

from document_ingestion_models import IngestionResult, PolicyVersionLookup
from document_ingestion_service import DocumentIngestionService
from document_repository import PostgreSQLDocumentRepository
from policy_ingestion_service import PolicyIngestionService


@pytest.fixture
def setup_policy():
    doc = Document(
        page_content="Pending refunds are excluded.",
        metadata={"policy_id": "LAUNDRY_RECON", "document_version": "V3"},
    )
    ingestion = Mock(spec=DocumentIngestionService)
    repo = Mock(spec=PostgreSQLDocumentRepository)
    repo.get_policy_version.return_value = None
    return PolicyIngestionService(ingestion, repo), doc, ingestion, repo


def test_new_policy(setup_policy):
    service, doc, ingestion, repo = setup_policy
    result = IngestionResult(parents={}, embedded_chunks=[])
    ingestion.ingest.return_value = result
    version_id = uuid4()
    repo.store_policy.return_value = version_id

    assert service.ingest(doc) == version_id
    repo.get_policy_version.assert_called_once_with("LAUNDRY_RECON", "V3")
    ingestion.ingest.assert_called_once_with(doc)
    repo.store_policy.assert_called_once_with(
        doc, result, sha256(doc.page_content.encode()).hexdigest()
    )


def test_duplicate_skips_processing(setup_policy):
    service, doc, ingestion, repo = setup_policy
    existing = PolicyVersionLookup(
        policy_version_id=uuid4(),
        content_hash=sha256(doc.page_content.encode()).hexdigest(),
    )
    repo.get_policy_version.return_value = existing

    assert service.ingest(doc) == existing.policy_version_id
    ingestion.ingest.assert_not_called()
    repo.store_policy.assert_not_called()


def test_version_conflict(setup_policy):
    service, doc, ingestion, repo = setup_policy
    repo.get_policy_version.return_value = PolicyVersionLookup(
        policy_version_id=uuid4(),
        content_hash=sha256(b"Different policy text").hexdigest(),
    )

    with pytest.raises(ValueError, match="different content"):
        service.ingest(doc)

    ingestion.ingest.assert_not_called()
    repo.store_policy.assert_not_called()


@pytest.mark.parametrize("stage", ["lookup", "embedding", "storage"])
def test_failure_propagates(setup_policy, stage):
    service, doc, ingestion, repo = setup_policy
    calls = [repo.get_policy_version, ingestion.ingest, repo.store_policy]
    index = ["lookup", "embedding", "storage"].index(stage)
    calls[index].side_effect = RuntimeError(stage)

    with pytest.raises(RuntimeError, match=stage):
        service.ingest(doc)

    for call in calls[:index + 1]:
        call.assert_called_once()
    for call in calls[index + 1:]:
        call.assert_not_called()