from hashlib import sha256
from math import ceil
from pathlib import Path
from uuid import UUID, uuid5

from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)


# 1. Configuration

NAMESPACE = UUID("bee8698e-d676-49ef-9205-ac21d240bec4")
POLICY_ID = "LAUNDRY_RECON"
VERSION = "V3"
CHUNK_SIZE = 80

DEFINITION_IDS = {
    "Gross Revenue": "GROSS_REV",
    "Net Revenue": "NET_REV",
    "Expected settlement": "EXPECTED_SETTLEMENT",
    "Bank amount": "BANK_AMOUNT",
    "Settlement deadline": "SETTLEMENT_DEADLINE",
    "Amount status": "AMOUNT_STATUS",
    "Timeliness status": "TIMELINESS_STATUS",
}


# 2. Estimate token count

def estimate_tokens(text: str) -> int:
    return ceil(len(text) / 4)


# 3. Locate the policy document

policy_path = (
    Path(__file__).resolve().parents[2]
    / "fixtures"
    / "laundry_reconciliation_v3"
    / "experiment_policy_and_metadata.md"
)


# 4. Configure parent splitting

header_splitter = MarkdownHeaderTextSplitter(
    headers_to_split_on=[
        ("#", "document"),
        ("##", "section"),
        ("###", "definition"),
    ],
    strip_headers=False,
)


# 5. Configure child splitting

recursive_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=0,
    length_function=estimate_tokens,
    separators=[". ", " ", ""],
    keep_separator="end",
)


# 6. Read and split the document

text = policy_path.read_text(encoding="utf-8")

sections = header_splitter.split_text(text)

parents = {}
child_chunks = []


# 7. Create parent definitions

for parent in sections:

    name = parent.metadata.get("definition")

    if not name:
        continue  # Skip the document introduction.

    definition_id = DEFINITION_IDS[name]

    if definition_id in parents:
        raise ValueError(f"Duplicate definition: {name}")

    # Stable across document versions
    logical_id = uuid5(
        NAMESPACE,
        f"{POLICY_ID}:{definition_id}",
    )

    # Specific to this document version
    parent_id = uuid5(logical_id, VERSION)

    parent.metadata.update({
        "document_version": VERSION,
        "document_type": "business_policy",
        "source_file": policy_path.name,
        "evaluation_snapshot": "2026-11-20",
        "policy_id": POLICY_ID,
        "definition_id": definition_id,
        "logical_definition_id": str(logical_id),
        "parent_id": str(parent_id),
    })

    parents[definition_id] = parent


    # 8. Create child chunks

    children = recursive_splitter.split_documents([parent])

    for index, child in enumerate(children, start=1):

        embedding_input = child.page_content

        digest = sha256(
            embedding_input.encode("utf-8")
        ).hexdigest()

        child.metadata.update({
            "chunk_id": str(
                uuid5(parent_id, f"{index}:{digest}")
            ),
            "chunk_index": index,
            "chunk_count": len(children),
            "estimated_tokens": estimate_tokens(embedding_input),
            "embedding_input_hash": digest,
        })

        child_chunks.append(child)


# 9. Validate definition coverage

assert set(parents) == set(
    DEFINITION_IDS.values()
), "Missing definition"


# 10. Validate unique child IDs

assert len({
    c.metadata["chunk_id"]
    for c in child_chunks
}) == len(child_chunks)


# 11. Validate chunk sizes

for child in child_chunks:
    assert 0 < child.metadata["estimated_tokens"] <= CHUNK_SIZE


# 12. Validate content preservation
# Assumes zero overlap for this experiment.

for definition_id, parent in parents.items():

    parts = [
        c.page_content
        for c in child_chunks
        if c.metadata["parent_id"] == parent.metadata["parent_id"]
    ]

    rebuilt = " ".join(parts)

    assert rebuilt.split() == parent.page_content.split(), definition_id


    # 13. Validate critical business conditions

    if definition_id == "NET_REV":

        assert (
            "processed refunds recognized on the refund date"
            in rebuilt
        )

        assert "Pending refunds are excluded." in rebuilt

        assert (
            "A refund-only day can have negative Net Revenue."
            in rebuilt
        )


# 14. Display results

for child in child_chunks:
    print(child.metadata)
    print(child.page_content)
    print("-" * 80)


print(f"{len(parents)} definitions | {len(child_chunks)} child chunks")

print("All demo checks passed.")