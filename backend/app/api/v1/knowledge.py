"""API routes for Phase 4.4 Knowledge Base management, RBAC search, and grounded RAG."""

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import LLMGateway
from app.api.deps import get_db, require_roles
from app.models.knowledge import KnowledgeDocument
from app.models.user import User, UserRole
from app.schemas.knowledge import (
    KnowledgeDiagnosticsResponse,
    KnowledgeDocumentIngestRequest,
    KnowledgeDocumentIngestResponse,
    KnowledgeDocumentListResponse,
    KnowledgeDocumentResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    RagQueryRequest,
    RagQueryResponse,
)
from app.services.rag_service import (
    execute_rag_query,
    get_knowledge_diagnostics,
    get_rag_llm_gateway,
    ingest_knowledge_document,
    search_knowledge_base,
)

router = APIRouter(prefix="/api/v1", tags=["knowledge-rag"])


@router.post(
    "/admin/knowledge/documents",
    response_model=KnowledgeDocumentIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
def ingest_kb_document_endpoint(
    payload: KnowledgeDocumentIngestRequest,
    acting_admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> KnowledgeDocumentIngestResponse:
    """Admin creates or idempotently ingests a versioned knowledge base document."""
    doc, skipped, superseded_count = ingest_knowledge_document(
        db,
        acting_admin=acting_admin,
        payload=payload,
    )
    return KnowledgeDocumentIngestResponse(
        document=KnowledgeDocumentResponse.model_validate(doc),
        idempotent_skip=skipped,
        superseded_versions=superseded_count,
    )


@router.get(
    "/admin/knowledge/documents",
    response_model=KnowledgeDocumentListResponse,
)
def list_kb_documents_endpoint(
    _acting_admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> KnowledgeDocumentListResponse:
    """Admin lists all knowledge documents and versions."""
    rows = list(
        db.scalars(
            select(KnowledgeDocument).order_by(
                KnowledgeDocument.source_key.asc(),
                KnowledgeDocument.version.desc(),
            )
        ).all()
    )
    return KnowledgeDocumentListResponse(
        items=[KnowledgeDocumentResponse.model_validate(r) for r in rows],
        total=len(rows),
    )


@router.get(
    "/admin/knowledge/documents/{source_key}/versions",
    response_model=KnowledgeDocumentListResponse,
)
def list_kb_document_versions_endpoint(
    source_key: str = Path(..., min_length=2, max_length=127),
    _acting_admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> KnowledgeDocumentListResponse:
    """Admin inspects complete version history for a knowledge document source_key."""
    rows = list(
        db.scalars(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.source_key == source_key.strip().lower())
            .order_by(KnowledgeDocument.version.desc())
        ).all()
    )
    return KnowledgeDocumentListResponse(
        items=[KnowledgeDocumentResponse.model_validate(r) for r in rows],
        total=len(rows),
    )


@router.get(
    "/admin/knowledge/diagnostics",
    response_model=KnowledgeDiagnosticsResponse,
)
def get_kb_diagnostics_endpoint(
    _acting_admin: User = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> KnowledgeDiagnosticsResponse:
    """Admin inspects honest pgvector availability and knowledge base indexing counts."""
    return get_knowledge_diagnostics(db)


@router.post(
    "/knowledge/search",
    response_model=KnowledgeSearchResponse,
)
def search_kb_endpoint(
    payload: KnowledgeSearchRequest,
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> KnowledgeSearchResponse:
    """RBAC-scoped keyword/hybrid policy document search for officers and admins."""
    return search_knowledge_base(db, user=current_user, payload=payload)


@router.post(
    "/knowledge/rag-query",
    response_model=RagQueryResponse,
)
def rag_query_endpoint(
    payload: RagQueryRequest,
    current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
    llm_gateway: LLMGateway = Depends(get_rag_llm_gateway),
) -> RagQueryResponse:
    """Evidence-grounded RAG policy Q&A with strict citation validation."""
    return execute_rag_query(
        db,
        user=current_user,
        payload=payload,
        llm_gateway=llm_gateway,
    )
