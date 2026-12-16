from hashlib import sha256
from math import ceil
from uuid import UUID, uuid5

from langchain_core.documents import Document
from langchain_text_splitters import (
    MarkdownHeaderTextSplitter,
    RecursiveCharacterTextSplitter,
)

from document_ingestion_models import ChunkingResult


def estimate_tokens(text: str) -> int:
    return ceil(len(text) / 4)


class DocumentChunker:
    """
    Splits Markdown policy documents into parent definitions
    and child chunks with enriched metadata.

    Currently supports Markdown-formatted text.
    """

    NAMESPACE = UUID("bee8698e-d676-49ef-9205-ac21d240bec4")

    def __init__(self, definition_ids: dict[str, str], chunk_size: int = 80,chunk_overlap: int = 0,
    ):
        self.definition_ids = definition_ids.copy()

        self.header_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=[
                ("#", "document"),
                ("##", "section"),
                ("###", "definition"),
            ],
            strip_headers=False,
        )

        self.recursive_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            length_function=estimate_tokens,
            separators=[". ", " ", ""],
            keep_separator="end",
        )

    def chunk(self, document: Document) -> ChunkingResult:

        if not document.page_content.strip():
            raise ValueError("Document content cannot be empty.")

        for field in ("policy_id", "document_version"):
            if not document.metadata.get(field):
                raise ValueError(f"Missing required metadata: {field}")

        sections = self.header_splitter.split_text(
            document.page_content
        )

        parents: dict[str, Document] = {}
        children: list[Document] = []

        for parent in sections:

            name = parent.metadata.get("definition")

            if not name:
                continue

            if name not in self.definition_ids:
                raise ValueError(f"Unknown definition: {name}")

            definition_id = self.definition_ids[name]

            if definition_id in parents:
                raise ValueError(f"Duplicate definition: {name}")

            self._enrich_parent(
                parent=parent,
                metadata=document.metadata,
                definition_id=definition_id,
            )

            parents[definition_id] = parent

            child_chunks = self._create_children(parent)

            children.extend(child_chunks)

        if not parents:
            raise ValueError("No valid definitions found.")

        return ChunkingResult(
            parents=parents,
            children=children,
        )

    def _enrich_parent(
        self,
        parent: Document,
        metadata: dict,
        definition_id: str,
    ) -> None:

        policy_id = metadata["policy_id"]
        version = metadata["document_version"]

        logical_id = uuid5(
            self.NAMESPACE,
            f"{policy_id}:{definition_id}",
        )

        parent_id = uuid5(logical_id, version)

        parent.metadata = {
            **metadata,
            **parent.metadata,
            "definition_id": definition_id,
            "logical_definition_id": str(logical_id),
            "parent_id": str(parent_id),
        }

    def _create_children(
        self,
        parent: Document,
    ) -> list[Document]:

        children = self.recursive_splitter.split_documents(
            [parent]
        )

        parent_id = UUID(parent.metadata["parent_id"])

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

        return children