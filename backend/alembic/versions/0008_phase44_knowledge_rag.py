"""Create Phase 4.4 knowledge_documents and knowledge_chunks tables.

Revision ID: 0008_phase44_knowledge_rag
Revises: 0007_phase43_triage_routing
Create Date: 2026-12-23 10:25:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_phase44_knowledge_rag"
down_revision: Union[str, Sequence[str], None] = "0007_phase43_triage_routing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("source_key", sa.String(length=128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=True),
        sa.Column("category_id", sa.String(length=32), nullable=True),
        sa.Column("source_origin", sa.String(length=32), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("access_scope", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("content_text", sa.Text(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name="valid_kb_doc_version"),
        sa.CheckConstraint("chunk_count >= 0", name="valid_kb_doc_chunk_count"),
        sa.CheckConstraint("length(content_sha256) = 64", name="valid_kb_doc_sha256_len"),
        sa.CheckConstraint(
            "source_origin IN ('SYNTHETIC_DEMO', 'OFFICIAL_POLICY', 'INTERNAL_SOP')",
            name="valid_kb_doc_source_origin",
        ),
        sa.CheckConstraint(
            "access_scope IN ('PUBLIC_CITIZEN', 'OFFICER_ALL', 'OFFICER_DEPARTMENT', 'ADMIN_ONLY')",
            name="valid_kb_doc_access_scope",
        ),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'SUPERSEDED', 'ARCHIVED')",
            name="valid_kb_doc_status",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["department_directory.department_id"],
            name="fk_kb_docs_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["grievance_category_master.category_id"],
            name="fk_kb_docs_category",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            name="fk_kb_docs_created_by_user",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("document_id", name="pk_knowledge_documents"),
        sa.UniqueConstraint("source_key", "version", name="uq_kb_doc_source_version"),
    )
    op.create_index("ix_knowledge_documents_source_key", "knowledge_documents", ["source_key"])
    op.create_index("ix_knowledge_documents_department_id", "knowledge_documents", ["department_id"])
    op.create_index("ix_knowledge_documents_category_id", "knowledge_documents", ["category_id"])
    op.create_index("ix_knowledge_documents_status", "knowledge_documents", ["status"])
    op.create_index(
        "ix_kb_docs_dept_cat_status",
        "knowledge_documents",
        ["department_id", "category_id", "status"],
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("chunk_id", sa.String(length=64), nullable=False),
        sa.Column("document_id", sa.String(length=36), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("chunk_text", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("department_id", sa.String(length=32), nullable=True),
        sa.Column("category_id", sa.String(length=32), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("embedding_provider", sa.String(length=32), nullable=True),
        sa.Column("embedding_model", sa.String(length=64), nullable=True),
        sa.Column("embedding_status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("chunk_index >= 0", name="valid_kb_chunk_index"),
        sa.CheckConstraint("token_count >= 0", name="valid_kb_chunk_token_count"),
        sa.CheckConstraint("length(content_sha256) = 64", name="valid_kb_chunk_sha256_len"),
        sa.CheckConstraint(
            "embedding_status IN ('PENDING_PGVECTOR', 'NOT_CONFIGURED', 'INDEXED')",
            name="valid_kb_chunk_embedding_status",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["knowledge_documents.document_id"],
            name="fk_kb_chunks_document",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["department_directory.department_id"],
            name="fk_kb_chunks_department",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["grievance_category_master.category_id"],
            name="fk_kb_chunks_category",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("chunk_id", name="pk_knowledge_chunks"),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_kb_chunk_doc_index"),
    )
    op.create_index("ix_knowledge_chunks_document_id", "knowledge_chunks", ["document_id"])
    op.create_index("ix_kb_chunks_dept_cat", "knowledge_chunks", ["department_id", "category_id"])


def downgrade() -> None:
    op.drop_index("ix_kb_chunks_dept_cat", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_document_id", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")

    op.drop_index("ix_kb_docs_dept_cat_status", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_status", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_category_id", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_department_id", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_source_key", table_name="knowledge_documents")
    op.drop_table("knowledge_documents")
