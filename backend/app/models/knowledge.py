"""ORM models for Phase 4.4 Knowledge Base documents, versions, and chunks."""

from datetime import date, datetime
from enum import Enum
import json
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime, utc_now


DEFAULT_EMBEDDING_DIMENSIONS = 768


class EmbeddingVectorType(TypeDecorator):
    """Dual-dialect embedding vector type: pgvector ``vector(N)`` on PostgreSQL, JSON text on SQLite."""

    impl = Text
    cache_ok = True
    comparator_factory = Vector.comparator_factory

    def __init__(self, dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS) -> None:
        super().__init__()
        self.dimensions = dimensions

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dimensions))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return [float(x) for x in value]
        return json.dumps([float(x) for x in value])

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return [float(x) for x in value]
        return [float(x) for x in json.loads(value)]


class KnowledgeSourceOrigin(str, Enum):
    """Provenance classification separating synthetic demo docs from official policy."""

    SYNTHETIC_DEMO = "SYNTHETIC_DEMO"
    OFFICIAL_POLICY = "OFFICIAL_POLICY"
    INTERNAL_SOP = "INTERNAL_SOP"


class KnowledgeAccessScope(str, Enum):
    """Role and department visibility scope for knowledge base documents."""

    PUBLIC_CITIZEN = "PUBLIC_CITIZEN"
    OFFICER_ALL = "OFFICER_ALL"
    OFFICER_DEPARTMENT = "OFFICER_DEPARTMENT"
    ADMIN_ONLY = "ADMIN_ONLY"


class KnowledgeDocumentStatus(str, Enum):
    """Version lifecycle state for knowledge base documents."""

    ACTIVE = "ACTIVE"
    SUPERSEDED = "SUPERSEDED"
    ARCHIVED = "ARCHIVED"


class KnowledgeEmbeddingStatus(str, Enum):
    """Honest embedding readiness status (never fakes pgvector semantic indexing)."""

    PENDING_PGVECTOR = "PENDING_PGVECTOR"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    INDEXED = "INDEXED"


class KnowledgeDocument(Base):
    """Versioned knowledge base document supporting deterministic superseding and checksums."""

    __tablename__ = "knowledge_documents"
    __table_args__ = (
        UniqueConstraint("source_key", "version", name="uq_kb_doc_source_version"),
        CheckConstraint("version >= 1", name="valid_kb_doc_version"),
        CheckConstraint("chunk_count >= 0", name="valid_kb_doc_chunk_count"),
        CheckConstraint("length(content_sha256) = 64", name="valid_kb_doc_sha256_len"),
        CheckConstraint(
            "source_origin IN ('SYNTHETIC_DEMO', 'OFFICIAL_POLICY', 'INTERNAL_SOP')",
            name="valid_kb_doc_source_origin",
        ),
        CheckConstraint(
            "access_scope IN ('PUBLIC_CITIZEN', 'OFFICER_ALL', 'OFFICER_DEPARTMENT', 'ADMIN_ONLY')",
            name="valid_kb_doc_access_scope",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'SUPERSEDED', 'ARCHIVED')",
            name="valid_kb_doc_status",
        ),
        Index("ix_kb_docs_dept_cat_status", "department_id", "category_id", "status"),
    )

    document_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    source_key: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    department_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_kb_docs_department",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )
    category_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey(
            "grievance_category_master.category_id",
            name="fk_kb_docs_category",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )
    source_origin: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=KnowledgeSourceOrigin.SYNTHETIC_DEMO.value,
    )
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    access_scope: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=KnowledgeAccessScope.OFFICER_DEPARTMENT.value,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=KnowledgeDocumentStatus.ACTIVE.value,
        index=True,
    )
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_text: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by_user_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey(
            "users.user_id",
            name="fk_kb_docs_created_by_user",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
        onupdate=utc_now,
    )


class KnowledgeChunk(Base):
    """Stable, citable knowledge chunk linked to a specific document version."""

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_kb_chunk_doc_index"),
        CheckConstraint("chunk_index >= 0", name="valid_kb_chunk_index"),
        CheckConstraint("token_count >= 0", name="valid_kb_chunk_token_count"),
        CheckConstraint("length(content_sha256) = 64", name="valid_kb_chunk_sha256_len"),
        CheckConstraint(
            "embedding_status IN ('PENDING_PGVECTOR', 'NOT_CONFIGURED', 'INDEXED')",
            name="valid_kb_chunk_embedding_status",
        ),
        Index("ix_kb_chunks_dept_cat", "department_id", "category_id"),
    )

    chunk_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey(
            "knowledge_documents.document_id",
            name="fk_kb_chunks_document",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    department_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey(
            "department_directory.department_id",
            name="fk_kb_chunks_department",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    category_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey(
            "grievance_category_master.category_id",
            name="fk_kb_chunks_category",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    embedding_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=KnowledgeEmbeddingStatus.PENDING_PGVECTOR.value,
    )
    embedding: Mapped[list[float] | None] = mapped_column(
        EmbeddingVectorType(DEFAULT_EMBEDDING_DIMENSIONS),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(),
        nullable=False,
        server_default=func.now(),
        default=utc_now,
    )
