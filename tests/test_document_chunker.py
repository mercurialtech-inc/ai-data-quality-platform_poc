from hashlib import sha256
from math import ceil
from uuid import UUID

import pytest
from langchain_core.documents import Document

from document_chunker import DocumentChunker, estimate_tokens


TEXT = """# Policy
## Revenue
### Gross Revenue
Include completed payments.
### Net Revenue
Deduct processed refunds. Pending refunds are excluded.
A refund-only day can have negative Net Revenue.
"""


def source(text=TEXT, version="V3", policy="REVENUE"):
    return Document(
        page_content=text,
        metadata={
            "policy_id": policy,
            "document_version": version,
            "source_file": "policy.md",
        },
    )


@pytest.fixture
def chunker():
    return DocumentChunker(
        definition_ids={
            "Gross Revenue": "GROSS_REV",
            "Net Revenue": "NET_REV",
        },
        chunk_size=16,
        chunk_overlap=0,
    )


# Validate parent-child relationships and content
def test_links_metadata_size_and_content_preservation(chunker):

    doc = source()
    original = doc.model_copy(deep=True)

    result = chunker.chunk(doc)

    # Original document remains unchanged
    assert doc == original

    # Expected parent definitions
    assert set(result.parents) == {"GROSS_REV", "NET_REV"}

    # Unique parent IDs
    assert len({
        p.metadata["parent_id"]
        for p in result.parents.values()
    }) == 2

    # Unique child IDs
    assert len({
        c.metadata["chunk_id"]
        for c in result.children
    }) == len(result.children)

    assert len(result.children) > 2

    # Children belong to existing definitions
    assert {
        c.metadata["definition_id"]
        for c in result.children
    } == set(result.parents)

    for key, parent in result.parents.items():

        meta = parent.metadata

        # Verify source metadata inheritance
        assert doc.metadata.items() <= meta.items()

        assert meta["document"] == "Policy"
        assert meta["section"] == "Revenue"
        assert meta["definition_id"] == key

        # Validate UUID format
        UUID(meta["logical_definition_id"])
        UUID(meta["parent_id"])

        parts = [
            c for c in result.children
            if c.metadata["definition_id"] == key
        ]

        assert parts

        # Verify content preservation with zero overlap
        assert (
            " ".join(c.page_content for c in parts).split()
            == parent.page_content.split()
        )

        for i, child in enumerate(parts, start=1):

            m = child.metadata

            # Verify parent metadata inheritance
            assert meta.items() <= m.items()

            assert m["chunk_index"] == i
            assert m["chunk_count"] == len(parts)

            # Verify estimated token count
            assert (
                0
                < m["estimated_tokens"]
                == ceil(len(child.page_content) / 4)
                <= 16
            )

            # Verify content hash
            assert m["embedding_input_hash"] == sha256(
                child.page_content.encode()
            ).hexdigest()

            UUID(m["chunk_id"])


# Validate deterministic IDs and version changes
def test_repeatable_ids_and_version_isolation(chunker):

    old = chunker.chunk(source())

    assert old == chunker.chunk(source())

    new = chunker.chunk(source(version="V4"))
    other = chunker.chunk(source(policy="OTHER"))

    for key, parent in old.parents.items():

        a = parent.metadata
        b = new.parents[key].metadata

        # Stable logical definition across versions
        assert (
            a["logical_definition_id"]
            == b["logical_definition_id"]
        )

        # Different parent IDs across versions
        assert a["parent_id"] != b["parent_id"]

        # Different policies produce different logical IDs
        assert (
            a["logical_definition_id"]
            != other.parents[key].metadata["logical_definition_id"]
        )

    for a, b in zip(old.children, new.children, strict=True):

        assert a.metadata["chunk_id"] != b.metadata["chunk_id"]

        # Unchanged text retains the same content hash
        assert (
            a.metadata["embedding_input_hash"]
            == b.metadata["embedding_input_hash"]
        )


# Validate content changes within the same version
def test_edited_content_changes_child_identity(chunker):

    a = chunker.chunk(
        source("### Net Revenue\nRefund A")
    ).children[0].metadata

    b = chunker.chunk(
        source("### Net Revenue\nRefund B")
    ).children[0].metadata

    assert a["parent_id"] == b["parent_id"]
    assert a["chunk_id"] != b["chunk_id"]

    assert (
        a["embedding_input_hash"]
        != b["embedding_input_hash"]
    )


# Token estimation boundaries
@pytest.mark.parametrize(
    "size, expected",
    [
        (0, 0),
        (1, 1),
        (4, 1),
        (5, 2),
    ],
)
def test_estimate_token_boundaries(size, expected):

    assert estimate_tokens("a" * size) == expected


# Missing mandatory metadata
@pytest.mark.parametrize(
    "field",
    ["policy_id", "document_version"],
)
def test_missing_metadata(chunker, field):

    doc = source()

    del doc.metadata[field]

    with pytest.raises(ValueError, match=field):
        chunker.chunk(doc)


# Invalid document structures
@pytest.mark.parametrize(
    "text, message",
    [
        ("", "cannot be empty"),
        (" \n ", "cannot be empty"),
        ("# Introduction\nNo definitions", "No valid definitions"),
        ("### Unknown\nExample", "Unknown definition"),
        (TEXT + "\n### Gross Revenue\nRepeated", "Duplicate definition"),
    ],
)
def test_invalid_documents(chunker, text, message):

    with pytest.raises(ValueError, match=message):
        chunker.chunk(source(text))