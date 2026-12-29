"""Phase 4.4 Knowledge Base ingestion, RBAC search, and evidence-grounded RAG service."""

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import (
    AIGatewayError,
    AIRequest,
    AgentExecutionMetadata,
    LLMGateway,
    add_ai_domain_audit,
    add_gateway_success_audit,
    build_ai_config,
    default_prompt_registry,
    record_gateway_failure_audit,
    redact_grievance_text,
)
from app.ai.embedding_service import (
    EmbeddingError,
    EmbeddingQuotaError,
    EmbeddingService,
    get_embedding_service,
)
from app.ai.rag_audit import (
    AI_KB_DOCUMENT_INGESTED_ACTION,
    AI_RAG_ACCESS_DENIED_ACTION,
    AI_RAG_CITATION_VALIDATION_FAILED_ACTION,
    AiKbDocumentIngestedMetadata,
    AiRagAccessDeniedMetadata,
    AiRagCitationValidationFailedMetadata,
    ensure_rag_audit_schemas_registered,
)
from app.ai.rag_contracts import RAGModelAnswerOutput
from app.ai.rag_ingestion import (
    chunk_document_text,
    normalize_document_text,
    sha256_text,
    validate_content_format,
    validate_source_key,
)
from app.ai.rag_retrieval import (
    detect_pgvector_status,
    retrieve_historical_cases,
    retrieve_knowledge_chunks,
)
from app.config import settings
from app.core.correlation import get_correlation_id
from app.db.types import utc_now
from app.models.audit_log import (
    AuditAction,
    AuditActorType,
    AuditAgentName,
    AuditOutcome,
    AuditResourceType,
)
from app.models.category_master import GrievanceCategoryMaster
from app.models.department import DepartmentDirectory
from app.models.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeDocumentStatus,
    KnowledgeEmbeddingStatus,
)
from app.models.user import User, UserRole
from app.schemas.audit import AiRagRetrievedMetadata
from app.schemas.knowledge import (
    KnowledgeDiagnosticsResponse,
    KnowledgeDocumentIngestRequest,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    RagQueryRequest,
    RagQueryResponse,
)
from app.services.audit_service import add_success_audit, record_business_failure_audit
from app.services.lifecycle_service import _lock_ctx


def get_rag_llm_gateway() -> LLMGateway:
    return LLMGateway(config=build_ai_config(settings))


def ingest_knowledge_document(
    db: Session,
    *,
    acting_admin: User,
    payload: KnowledgeDocumentIngestRequest,
    embedding_service: EmbeddingService | None = None,
) -> tuple[KnowledgeDocument, bool, int]:
    """Validate, normalize, checksum, chunk, and idempotently ingest a versioned KB document."""
    ensure_rag_audit_schemas_registered()
    try:
        source_key = validate_source_key(payload.source_key)
        validate_content_format(payload.content_format)
        normalized = normalize_document_text(payload.content_text)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    content_sha = sha256_text(normalized)
    correlation_id = get_correlation_id()

    with _lock_ctx(db):
        if payload.department_id is not None and db.get(DepartmentDirectory, payload.department_id) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown department_id '{payload.department_id}'.",
            )
        if payload.category_id is not None and db.get(GrievanceCategoryMaster, payload.category_id) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Unknown category_id '{payload.category_id}'.",
            )

        existing = db.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.source_key == source_key,
                KnowledgeDocument.version == payload.version,
            )
        )
        if existing is not None:
            if existing.content_sha256 == content_sha:
                add_success_audit(
                    db,
                    action=AI_KB_DOCUMENT_INGESTED_ACTION,
                    actor_type=AuditActorType.ADMIN,
                    actor_user_id=acting_admin.user_id,
                    resource_type=AuditResourceType.POLICY,
                    resource_id=existing.document_id,
                    correlation_id=correlation_id,
                    metadata=AiKbDocumentIngestedMetadata(
                        source_key=source_key,
                        version=existing.version,
                        chunk_count=existing.chunk_count,
                        superseded_versions=0,
                        is_synthetic=existing.is_synthetic,
                        idempotent_skip=True,
                        department_id=existing.department_id,
                        category_id=existing.category_id,
                        outcome_reason="idempotent_skip",
                    ),
                )
                db.commit()
                return existing, True, 0
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Document '{source_key}' version {payload.version} already exists "
                    "with different content checksum; publish a new version instead."
                ),
            )

        # Deterministically supersede any prior ACTIVE versions for the same source_key
        prior_actives = list(
            db.scalars(
                select(KnowledgeDocument).where(
                    KnowledgeDocument.source_key == source_key,
                    KnowledgeDocument.status == KnowledgeDocumentStatus.ACTIVE.value,
                )
            ).all()
        )
        now = utc_now()
        for prior in prior_actives:
            prior.status = KnowledgeDocumentStatus.SUPERSEDED.value
            prior.updated_at = now

        prepared_chunks = chunk_document_text(
            normalized,
            source_key=source_key,
            version=payload.version,
        )

        # Attempt embedding generation prior to INSERT to avoid UPDATE permissions for runtime.
        vectors: list[list[float]] | None = None
        emb_provider_name: str | None = None
        emb_model_name: str | None = None
        emb_status = KnowledgeEmbeddingStatus.PENDING_PGVECTOR.value

        try:
            emb_svc = embedding_service or get_embedding_service(settings)
            vectors = emb_svc.embed_texts(
                [c.chunk_text for c in prepared_chunks],
                task_type="RETRIEVAL_DOCUMENT",
                title=payload.title,
            )
            if len(vectors) != len(prepared_chunks):
                raise EmbeddingError(
                    f"Expected {len(prepared_chunks)} embeddings, got {len(vectors)}."
                )
            emb_provider_name = getattr(emb_svc, "provider_name", settings.ai_embedding_provider)
            emb_model_name = getattr(emb_svc, "model_name", settings.ai_embedding_model)
            emb_status = KnowledgeEmbeddingStatus.INDEXED.value
        except (EmbeddingError, Exception):
            # Fail safely to PENDING_PGVECTOR so ingestion is not blocked on network/quota/config issues
            emb_provider_name = None
            emb_model_name = None
            emb_status = KnowledgeEmbeddingStatus.PENDING_PGVECTOR.value
            vectors = None

        doc = KnowledgeDocument(
            source_key=source_key,
            version=payload.version,
            title=payload.title,
            department_id=payload.department_id,
            category_id=payload.category_id,
            source_origin=payload.source_origin.value,
            is_synthetic=payload.is_synthetic,
            access_scope=payload.access_scope.value,
            status=KnowledgeDocumentStatus.ACTIVE.value,
            effective_date=payload.effective_date,
            expiry_date=payload.expiry_date,
            content_sha256=content_sha,
            content_text=normalized,
            chunk_count=len(prepared_chunks),
            created_by_user_id=acting_admin.user_id,
            created_at=now,
            updated_at=now,
        )
        db.add(doc)
        db.flush()

        for idx, pc in enumerate(prepared_chunks):
            chunk_vec = vectors[idx] if vectors and idx < len(vectors) else None
            db.add(
                KnowledgeChunk(
                    chunk_id=pc.chunk_id,
                    document_id=doc.document_id,
                    chunk_index=pc.chunk_index,
                    chunk_text=pc.chunk_text,
                    content_sha256=pc.content_sha256,
                    department_id=doc.department_id,
                    category_id=doc.category_id,
                    token_count=pc.token_count,
                    embedding_provider=emb_provider_name,
                    embedding_model=emb_model_name,
                    embedding_status=emb_status,
                    embedding=chunk_vec,
                    created_at=now,
                )
            )

        add_success_audit(
            db,
            action=AI_KB_DOCUMENT_INGESTED_ACTION,
            actor_type=AuditActorType.ADMIN,
            actor_user_id=acting_admin.user_id,
            resource_type=AuditResourceType.POLICY,
            resource_id=doc.document_id,
            correlation_id=correlation_id,
            metadata=AiKbDocumentIngestedMetadata(
                source_key=source_key,
                version=doc.version,
                chunk_count=len(prepared_chunks),
                superseded_versions=len(prior_actives),
                is_synthetic=doc.is_synthetic,
                idempotent_skip=False,
                department_id=doc.department_id,
                category_id=doc.category_id,
                outcome_reason=(
                    "superseded_and_ingested" if prior_actives else "ingested"
                ),
            ),
        )
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Concurrent ingestion conflict for '{source_key}' version {payload.version}; "
                    "retry or publish a new version."
                ),
            ) from exc
        db.refresh(doc)
        return doc, False, len(prior_actives)


def _enforce_officer_dept_request(
    db: Session,
    *,
    user: User,
    requested_dept_id: str | None,
) -> None:
    if (
        user.role == UserRole.OFFICER.value
        and requested_dept_id is not None
        and requested_dept_id != user.department_id
    ):
        ensure_rag_audit_schemas_registered()
        record_business_failure_audit(
            db,
            action=AI_RAG_ACCESS_DENIED_ACTION,
            actor_type=AuditActorType.OFFICER,
            actor_user_id=user.user_id,
            resource_type=AuditResourceType.POLICY,
            resource_id=None,
            outcome=AuditOutcome.DENIED,
            correlation_id=get_correlation_id(),
            metadata=AiRagAccessDeniedMetadata(
                actor_role=user.role,
                department_id=requested_dept_id,
                outcome_reason="cross_department_denied",
            ),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Officers cannot query another department's restricted knowledge scope.",
        )


def search_knowledge_base(
    db: Session,
    *,
    user: User,
    payload: KnowledgeSearchRequest,
) -> KnowledgeSearchResponse:
    _enforce_officer_dept_request(db, user=user, requested_dept_id=payload.department_id)
    hits, mode, insufficient, conflicting = retrieve_knowledge_chunks(
        db,
        user=user,
        query_text=payload.query,
        department_id=payload.department_id,
        category_id=payload.category_id,
        include_superseded=payload.include_superseded,
        top_k=payload.top_k,
        min_relevance_score=payload.min_relevance_score,
    )
    historical_cases = (
        retrieve_historical_cases(
            db,
            user=user,
            query_text=payload.query,
            department_id=payload.department_id,
            category_id=payload.category_id,
            top_k=payload.historical_top_k,
            min_relevance_score=payload.min_relevance_score,
        )
        if payload.include_historical_cases and payload.historical_top_k > 0
        else []
    )
    return KnowledgeSearchResponse(
        retrieval_mode=mode,
        semantic_retrieval_available=(mode == "HYBRID_PGVECTOR"),
        insufficient_evidence=insufficient,
        conflicting_evidence=conflicting,
        hits=hits,
        historical_cases=historical_cases,
    )


def execute_rag_query(
    db: Session,
    *,
    user: User,
    payload: RagQueryRequest,
    llm_gateway: LLMGateway,
) -> RagQueryResponse:
    """Retrieve RBAC-scoped policy evidence, run lock-free LLM grounding, and validate citations."""
    ensure_rag_audit_schemas_registered()
    _enforce_officer_dept_request(db, user=user, requested_dept_id=payload.department_id)

    hits, mode, insufficient, conflicting = retrieve_knowledge_chunks(
        db,
        user=user,
        query_text=payload.query,
        department_id=payload.department_id,
        category_id=payload.category_id,
        include_superseded=payload.include_superseded,
        top_k=payload.top_k,
        min_relevance_score=payload.min_relevance_score,
    )
    historical_cases = (
        retrieve_historical_cases(
            db,
            user=user,
            query_text=payload.query,
            department_id=payload.department_id,
            category_id=payload.category_id,
            top_k=payload.historical_top_k,
            min_relevance_score=payload.min_relevance_score,
        )
        if payload.include_historical_cases and payload.historical_top_k > 0
        else []
    )
    db.rollback()

    correlation_id = get_correlation_id()
    if insufficient or not hits:
        with _lock_ctx(db):
            add_success_audit(
                db,
                action=AuditAction.AI_RAG_RETRIEVED,
                actor_type=AuditActorType.AI_SYSTEM,
                actor_user_id=None,
                resource_type=AuditResourceType.POLICY,
                resource_id=None,
                correlation_id=correlation_id,
                agent_name=AuditAgentName.RAG_AGENT.value,
                model_name=llm_gateway.config.default_model,
                metadata=AiRagRetrievedMetadata(
                    agent_name=AuditAgentName.RAG_AGENT.value,
                    model_name=llm_gateway.config.default_model,
                    retrieved_case_count=0,
                    confidence=0.0,
                    outcome_reason="no_matches",
                ),
            )
            db.commit()
        return RagQueryResponse(
            retrieval_mode=mode,
            semantic_retrieval_available=(mode == "HYBRID_PGVECTOR"),
            advisory_only=True,
            insufficient_evidence=True,
            conflicting_evidence=conflicting,
            answer=(
                "Insufficient verified policy evidence was found to answer this query. "
                "Please consult the Department Directory or escalate to an Admin reviewer."
            ),
            recommended_officer_action="Manual policy verification required before taking action.",
            cited_chunk_ids=[],
            invalid_citations_rejected=0,
            conflicting_evidence_notes=[],
            retrieved_evidence=[],
            historical_cases=historical_cases,
        )

    evidence_text = "\n\n".join(
        f"[chunk_id={h.chunk_id} | source_key={h.source_key} | v{h.version} | status={h.status} | synthetic={h.is_synthetic}]\n"
        f"Title: {h.title}\n"
        f"Excerpt: {h.excerpt}"
        for h in hits
    )
    if historical_cases:
        hist_block = "\n\n".join(
            f"[HISTORICAL_CASE grievance_id={hc.grievance_id} | category={hc.category} | "
            f"status={hc.status} | sla_days={hc.sla_days} | origin={hc.data_origin}]\n"
            f"Complaint: {hc.complaint_excerpt}\n"
            f"Resolution: {hc.resolution_excerpt or 'N/A'}"
            for hc in historical_cases
        )
        evidence_text = f"{evidence_text}\n\n{hist_block}"
    redacted_q = redact_grievance_text(payload.query, policy_sensitive=False, policy_identity_hiding=False)
    redacted_evidence = redact_grievance_text(
        evidence_text,
        policy_sensitive=False,
        policy_identity_hiding=False,
        explicit_mode=redacted_q.summary.mode,
    )
    total_redactions = (
        redacted_q.summary.redactions_applied + redacted_evidence.summary.redactions_applied
    )
    rendered = default_prompt_registry.render(
        "rag.grounded_policy_answer",
        version="v1",
        variables={
            "evidence_chunks": redacted_evidence.redacted_text,
            "redacted_query": redacted_q.redacted_text or "[REDACTED]",
        },
    )
    exec_meta = AgentExecutionMetadata(
        agent_name=AuditAgentName.RAG_AGENT,
        correlation_id=correlation_id,
        grievance_id=None,
        prompt_id=rendered.metadata.prompt_id,
        prompt_version=rendered.metadata.version,
        redaction_mode=redacted_q.summary.mode,
    )

    try:
        ai_resp = llm_gateway.execute_structured(
            AIRequest(
                system_instruction=rendered.system_instruction,
                user_content=rendered.user_content,
                output_schema=RAGModelAnswerOutput,
                execution=exec_meta,
            )
        )
        assert isinstance(ai_resp.output, RAGModelAnswerOutput)
        llm_out = ai_resp.output
    except AIGatewayError as exc:
        record_gateway_failure_audit(
            db,
            execution=exec_meta,
            model_name=llm_gateway.config.default_model,
            provider=llm_gateway.provider.provider_name,
            error=exc,
            latency_ms=0,
            redactions_applied=total_redactions,
            resource_type=AuditResourceType.POLICY,
            resource_id=None,
            raise_on_audit_failure=False,
        )
        return RagQueryResponse(
            retrieval_mode=mode,
            semantic_retrieval_available=(mode == "HYBRID_PGVECTOR"),
            advisory_only=True,
            insufficient_evidence=True,
            conflicting_evidence=conflicting,
            answer=(
                "AI synthesis is currently unavailable; review the retrieved policy excerpts "
                "directly below."
            ),
            recommended_officer_action="Inspect retrieved policy excerpts manually.",
            cited_chunk_ids=[],
            invalid_citations_rejected=0,
            conflicting_evidence_notes=[],
            retrieved_evidence=hits,
            historical_cases=historical_cases,
        )

    # Strict citation verification: NEVER allow fabricated chunk IDs through
    allowed_ids = {h.chunk_id for h in hits}
    valid_citations = [cid for cid in llm_out.cited_chunk_ids if cid in allowed_ids]
    invalid_count = len(llm_out.cited_chunk_ids) - len(valid_citations)

    conflict_notes = list(llm_out.conflicting_evidence_notes)
    if conflicting and not conflict_notes:
        conflict_notes.append(
            "Multiple versions of the same policy source_key appeared in retrieved evidence."
        )

    with _lock_ctx(db):
        add_gateway_success_audit(
            db,
            response=ai_resp,
            redactions_applied=total_redactions,
            resource_type=AuditResourceType.POLICY,
            resource_id=None,
        )
        add_ai_domain_audit(
            db,
            action=AuditAction.AI_RAG_RETRIEVED,
            execution=exec_meta,
            model_name=ai_resp.model.resolved_model,
            resource_type=AuditResourceType.POLICY,
            resource_id=None,
            metadata=AiRagRetrievedMetadata(
                agent_name=AuditAgentName.RAG_AGENT.value,
                model_name=ai_resp.model.resolved_model,
                retrieved_case_count=len(hits),
                confidence=hits[0].score,
                outcome_reason="retrieved",
            ),
        )
        if invalid_count > 0:
            add_success_audit(
                db,
                action=AI_RAG_CITATION_VALIDATION_FAILED_ACTION,
                actor_type=AuditActorType.SYSTEM,
                actor_user_id=None,
                resource_type=AuditResourceType.POLICY,
                resource_id=None,
                correlation_id=correlation_id,
                metadata=AiRagCitationValidationFailedMetadata(
                    agent_name=AuditAgentName.RAG_AGENT.value,
                    invalid_citation_count=invalid_count,
                    valid_citation_count=len(valid_citations),
                    outcome_reason="fabricated_citations_stripped",
                ),
            )
        db.commit()

    return RagQueryResponse(
        retrieval_mode=mode,
        semantic_retrieval_available=(mode == "HYBRID_PGVECTOR"),
        advisory_only=True,
        insufficient_evidence=llm_out.insufficient_evidence or len(valid_citations) == 0,
        conflicting_evidence=conflicting or bool(conflict_notes),
        answer=llm_out.answer,
        recommended_officer_action=llm_out.recommended_officer_action,
        cited_chunk_ids=valid_citations,
        invalid_citations_rejected=invalid_count,
        conflicting_evidence_notes=conflict_notes,
        retrieved_evidence=hits,
        historical_cases=historical_cases,
    )


def get_knowledge_diagnostics(db: Session) -> KnowledgeDiagnosticsResponse:
    py_ok, srv_ok, db_ok, mode = detect_pgvector_status(db)
    total_docs = int(db.scalar(select(func.count(KnowledgeDocument.document_id))) or 0)
    active_docs = int(
        db.scalar(
            select(func.count(KnowledgeDocument.document_id)).where(
                KnowledgeDocument.status == KnowledgeDocumentStatus.ACTIVE.value
            )
        )
        or 0
    )
    superseded_docs = int(
        db.scalar(
            select(func.count(KnowledgeDocument.document_id)).where(
                KnowledgeDocument.status == KnowledgeDocumentStatus.SUPERSEDED.value
            )
        )
        or 0
    )
    total_chunks = int(db.scalar(select(func.count(KnowledgeChunk.chunk_id))) or 0)
    pending_chunks = int(
        db.scalar(
            select(func.count(KnowledgeChunk.chunk_id)).where(
                KnowledgeChunk.embedding_status == KnowledgeEmbeddingStatus.PENDING_PGVECTOR.value
            )
        )
        or 0
    )
    return KnowledgeDiagnosticsResponse(
        retrieval_mode=mode,
        pgvector_python_installed=py_ok,
        pgvector_server_extension_available=srv_ok,
        pgvector_db_extension_enabled=db_ok,
        total_documents=total_docs,
        active_documents=active_docs,
        superseded_documents=superseded_docs,
        total_chunks=total_chunks,
        pending_pgvector_chunks=pending_chunks,
    )
