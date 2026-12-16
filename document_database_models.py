from datetime import date, datetime
from uuid import UUID

from pgvector.sqlalchemy import VECTOR

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)

from sqlalchemy.dialects.postgresql import (
    JSONB,
    ExcludeConstraint,
)

from sqlalchemy.orm import Mapped, mapped_column

from database_models import Base


# ---------------------------------------------------
# 1. Policy Versions
# ---------------------------------------------------

class PolicyVersionORM(Base):

    __tablename__ = "policy_versions"

    policy_version_id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True
    )

    policy_id: Mapped[str] = mapped_column(Text)

    document_version: Mapped[str] = mapped_column(Text)

    document_name: Mapped[str] = mapped_column(Text)

    document_type: Mapped[str] = mapped_column(Text)

    source_file: Mapped[str] = mapped_column(Text)

    content_hash: Mapped[str] = mapped_column(Text)

    approval_status: Mapped[str] = mapped_column(
        Text,
        server_default="draft",
    )

    effective_from: Mapped[date | None] = mapped_column(Date)

    effective_to: Mapped[date | None] = mapped_column(Date)

    extra_metadata: Mapped[dict | None] = mapped_column(
        "metadata",
        JSONB,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (

        UniqueConstraint(
            "policy_id",
            "document_version",
            name="uq_policy_version",
        ),

        CheckConstraint(
            "approval_status IN ('draft', 'approved', 'rejected')",
            name="ck_policy_status",
        ),

        CheckConstraint(
            "approval_status <> 'approved' OR effective_from IS NOT NULL",
            name="ck_approved_start",
        ),

        CheckConstraint(
            "effective_to IS NULL OR "
            "(effective_from IS NOT NULL AND effective_to >= effective_from)",
            name="ck_policy_dates",
        ),

        ExcludeConstraint(
            ("policy_id", "="),
            (
                func.daterange(
                    effective_from,
                    effective_to,
                    "[]",
                ),
                "&&",
            ),
            where=text("approval_status = 'approved'"),
            name="ex_policy_approved_dates",
            using="gist",
        ),

        {"schema": "dq"},
    )


# ---------------------------------------------------
# 2. Document Parents
# ---------------------------------------------------

class DocumentParentORM(Base):

    __tablename__ = "document_parents"

    parent_id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
    )

    policy_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("dq.policy_versions.policy_version_id")
    )

    logical_definition_id: Mapped[UUID] = mapped_column(Uuid)

    definition_id: Mapped[str] = mapped_column(Text)

    definition_name: Mapped[str] = mapped_column(Text)

    section: Mapped[str | None] = mapped_column(Text)

    content: Mapped[str] = mapped_column(Text)

    content_hash: Mapped[str] = mapped_column(Text)

    extra_metadata: Mapped[dict | None] = mapped_column(
        "metadata",
        JSONB,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (

        UniqueConstraint(
            "policy_version_id",
            "definition_id",
            name="uq_parent_definition",
        ),

        {"schema": "dq"},
    )


# ---------------------------------------------------
# 3. Document Chunks
# ---------------------------------------------------

class DocumentChunkORM(Base):

    __tablename__ = "document_chunks"

    chunk_id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
    )

    parent_id: Mapped[UUID] = mapped_column(
        ForeignKey("dq.document_parents.parent_id")
    )

    chunk_index: Mapped[int] = mapped_column(Integer)

    content: Mapped[str] = mapped_column(Text)

    embedding = mapped_column(
        VECTOR(768),
        nullable=False,
    )

    embedding_input_hash: Mapped[str] = mapped_column(Text)

    embedding_model: Mapped[str] = mapped_column(Text)

    estimated_tokens: Mapped[int] = mapped_column(Integer)

    extra_metadata: Mapped[dict | None] = mapped_column(
        "metadata",
        JSONB,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (

        UniqueConstraint(
            "parent_id",
            "chunk_index",
            name="uq_chunk_position",
        ),

        CheckConstraint(
            "chunk_index >= 1",
            name="ck_chunk_position",
        ),

        CheckConstraint(
            "estimated_tokens > 0",
            name="ck_chunk_tokens",
        ),

        {"schema": "dq"},
    )