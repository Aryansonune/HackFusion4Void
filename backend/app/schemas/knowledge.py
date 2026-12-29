"""Pydantic v2 API schemas for Phase 4.4 Knowledge Base & Hybrid RAG endpoints."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.rag_contracts import HistoricalCaseEvidence, RetrievalMode, RetrievedChunkEvidence
from app.models.knowledge import (
    KnowledgeAccessScope,
    KnowledgeDocumentStatus,
    KnowledgeSourceOrigin,
)
from app.schemas.auth import validate_non_blank_text


class KnowledgeDocumentIngestRequest(BaseModel):
    """Admin request to create/ingest or re-ingest a versioned knowledge document."""

    model_config = ConfigDict(extra="forbid")

    source_key: str = Field(min_length=2, max_length=127)
    version: int = Field(default=1, ge=1, le=10000)
    title: str = Field(min_length=3, max_length=255)
    content_format: str = Field(default="text/markdown", max_length=32)
    content_text: str = Field(min_length=20, max_length=200_000)
    department_id: str | None = Field(default=None, max_length=32)
    category_id: str | None = Field(default=None, max_length=32)
    source_origin: KnowledgeSourceOrigin = KnowledgeSourceOrigin.SYNTHETIC_DEMO
    is_synthetic: bool = True
    access_scope: KnowledgeAccessScope = KnowledgeAccessScope.OFFICER_DEPARTMENT
    effective_date: date | None = None
    expiry_date: date | None = None

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        return validate_non_blank_text(value, "title")

    @model_validator(mode="after")
    def _validate_date_window(self) -> "KnowledgeDocumentIngestRequest":
        if (
            self.effective_date is not None
            and self.expiry_date is not None
            and self.expiry_date < self.effective_date
        ):
            raise ValueError("expiry_date must be on or after effective_date.")
        return self


class KnowledgeDocumentResponse(BaseModel):
    """Metadata view of a knowledge document version."""

    model_config = ConfigDict(from_attributes=True)

    document_id: str
    source_key: str
    version: int
    title: str
    department_id: str | None
    category_id: str | None
    source_origin: KnowledgeSourceOrigin
    is_synthetic: bool
    access_scope: KnowledgeAccessScope
    status: KnowledgeDocumentStatus
    effective_date: date | None
    expiry_date: date | None
    content_sha256: str
    chunk_count: int
    created_by_user_id: str | None
    created_at: datetime
    updated_at: datetime


class KnowledgeDocumentIngestResponse(BaseModel):
    document: KnowledgeDocumentResponse
    idempotent_skip: bool
    superseded_versions: int


class KnowledgeDocumentListResponse(BaseModel):
    items: list[KnowledgeDocumentResponse]
    total: int


class KnowledgeSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=2, max_length=2000)
    department_id: str | None = Field(default=None, max_length=32)
    category_id: str | None = Field(default=None, max_length=32)
    include_superseded: bool = False
    top_k: int = Field(default=5, ge=1, le=20)
    min_relevance_score: float = Field(default=0.15, ge=0.0, le=1.0)
    include_historical_cases: bool = True
    historical_top_k: int = Field(default=3, ge=0, le=10)

    @field_validator("query")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        return validate_non_blank_text(value, "query")


class KnowledgeSearchResponse(BaseModel):
    retrieval_mode: RetrievalMode
    semantic_retrieval_available: bool
    insufficient_evidence: bool
    conflicting_evidence: bool
    hits: list[RetrievedChunkEvidence]
    historical_cases: list[HistoricalCaseEvidence] = Field(default_factory=list)


class RagQueryRequest(KnowledgeSearchRequest):
    """Authorized officer/admin evidence-grounded RAG query request."""


class RagQueryResponse(BaseModel):
    retrieval_mode: RetrievalMode
    semantic_retrieval_available: bool
    advisory_only: bool = True
    insufficient_evidence: bool
    conflicting_evidence: bool
    answer: str
    recommended_officer_action: str
    cited_chunk_ids: list[str]
    invalid_citations_rejected: int
    conflicting_evidence_notes: list[str]
    retrieved_evidence: list[RetrievedChunkEvidence]
    historical_cases: list[HistoricalCaseEvidence] = Field(default_factory=list)


class KnowledgeDiagnosticsResponse(BaseModel):
    retrieval_mode: RetrievalMode
    pgvector_python_installed: bool
    pgvector_server_extension_available: bool
    pgvector_db_extension_enabled: bool
    total_documents: int
    active_documents: int
    superseded_documents: int
    total_chunks: int
    pending_pgvector_chunks: int
