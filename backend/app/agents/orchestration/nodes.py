"""LangGraph node implementations orchestrating existing HackFusion services."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable
import uuid

from fastapi import HTTPException
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.agents.orchestration.state import OrchestrationState
from app.ai import AIGatewayError, LLMGateway
from app.ai.errors import RETRYABLE_AI_ERROR_CODES
from app.ai.embedding_service import EmbeddingService
from app.core.correlation import get_correlation_id
from app.db.types import utc_now
from app.models.communication import CitizenCommunication, CommunicationLanguage, CommunicationType
from app.models.grievance import Grievance
from app.models.resolution_recommendation import RecommendationStatus, ResolutionRecommendation
from app.models.triage_recommendation import GrievanceTriageRecommendation
from app.models.user import User, UserRole
from app.models.workflow import (
    WorkflowApprovalGate,
    WorkflowStage,
    WorkflowStageEvent,
    WorkflowStageStatus,
    WorkflowStatus,
)
from app.schemas.communication import GenerateCommunicationRequest
from app.schemas.knowledge import RagQueryRequest
from app.schemas.recommendation import GenerateRecommendationRequest
from app.services.communication_service import generate_communication_draft
from app.services.duplicate_service import detect_duplicates_for_grievance
from app.services.rag_service import execute_rag_query
from app.services.recommendation_service import (
    build_grievance_context,
    generate_resolution_recommendation,
)
from app.services.triage_service import run_grievance_triage

_NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404, 409, 422}
_RETRYABLE_AI_ERROR_CODES = {code.value for code in RETRYABLE_AI_ERROR_CODES}


@dataclass
class OrchestrationRuntime:
    """Non-serializable runtime dependencies injected via RunnableConfig."""

    session_factory: Callable[[], Session]
    acting_user_id: str
    llm_gateway: LLMGateway
    embedding_service: EmbeddingService | None = None
    max_retries_per_stage: int = 1


def _get_runtime(config: RunnableConfig) -> OrchestrationRuntime:
    runtime = config.get("configurable", {}).get("runtime")
    if not isinstance(runtime, OrchestrationRuntime):
        raise RuntimeError("Missing OrchestrationRuntime in LangGraph configurable.")
    return runtime


def _iso_now() -> str:
    return utc_now().isoformat()


def _record_stage_event(
    runtime: OrchestrationRuntime,
    *,
    workflow_run_id: str,
    stage_name: str,
    stage_status: str,
    summary: str,
    started_at: datetime,
    attempt_number: int = 1,
    error_code: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    with runtime.session_factory() as db:
        event = WorkflowStageEvent(
            event_id=str(uuid.uuid4()),
            workflow_run_id=workflow_run_id,
            stage_name=stage_name,
            stage_status=stage_status,
            actor_user_id=runtime.acting_user_id,
            attempt_number=attempt_number,
            summary=summary[:500],
            error_code=error_code,
            metadata_json=metadata or {},
            correlation_id=get_correlation_id(),
            started_at=started_at,
            ended_at=utc_now(),
        )
        db.add(event)
        db.commit()


def _is_retryable_error(exc: Exception) -> bool:
    if isinstance(exc, HTTPException):
        return exc.status_code not in _NON_RETRYABLE_STATUS_CODES and exc.status_code >= 500
    if isinstance(exc, AIGatewayError):
        return exc.error_code.value in _RETRYABLE_AI_ERROR_CODES
    if isinstance(exc, TimeoutError):
        return True
    return False


def _safe_error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, HTTPException):
        return f"HTTP_{exc.status_code}", str(exc.detail)[:450]
    if isinstance(exc, AIGatewayError):
        return exc.error_code.value, str(exc)[:450]
    if isinstance(exc, TimeoutError):
        return "STAGE_TIMEOUT", "Stage execution timed out."
    return "STAGE_EXECUTION_ERROR", "Stage execution failed safely."


def _run_with_bounded_retry(
    runtime: OrchestrationRuntime,
    *,
    fn: Callable[[Session, User], Any],
) -> tuple[Any, int]:
    attempts = 0
    max_attempts = max(1, runtime.max_retries_per_stage + 1)
    while True:
        attempts += 1
        try:
            with runtime.session_factory() as db:
                user = db.get(User, runtime.acting_user_id)
                if user is None or not user.is_active:
                    raise HTTPException(status_code=403, detail="Acting user is inactive or missing.")
                result = fn(db, user)
                return result, attempts - 1
        except Exception as exc:
            if attempts < max_attempts and _is_retryable_error(exc):
                continue
            raise


def initialize_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    grievance_id = state["grievance_id"]

    with runtime.session_factory() as db:
        grievance = db.get(Grievance, grievance_id)
        if grievance is None:
            _record_stage_event(
                runtime,
                workflow_run_id=workflow_run_id,
                stage_name=WorkflowStage.INITIALIZE.value,
                stage_status=WorkflowStageStatus.FAILED.value,
                summary="Grievance not found during workflow initialization.",
                started_at=started_at,
                error_code="GRIEVANCE_NOT_FOUND",
            )
            return {
                "current_stage": WorkflowStage.INITIALIZE.value,
                "failed_stage": WorkflowStage.INITIALIZE.value,
                "error_code": "GRIEVANCE_NOT_FOUND",
                "safe_error_message": "Grievance not found.",
                "workflow_status": WorkflowStatus.FAILED.value,
            }

        context = {
            "grievance_id": grievance.grievance_id,
            "category_id": grievance.category_id,
            "department_id": grievance.department_id,
            "status": grievance.status,
            "priority": grievance.priority,
            "is_sensitive": bool(grievance.policy_sensitive or grievance.policy_identity_hiding),
            "language": state.get("language") or grievance.input_language or "en",
            "broad_location_taluka": grievance.broad_location_taluka,
        }

    _record_stage_event(
        runtime,
        workflow_run_id=workflow_run_id,
        stage_name=WorkflowStage.INITIALIZE.value,
        stage_status=WorkflowStageStatus.COMPLETED.value,
        summary="Validated grievance and constructed minimal authorized context.",
        started_at=started_at,
        metadata={"department_id": context["department_id"], "status": context["status"]},
    )
    completed = list(state.get("completed_stages") or [])
    if WorkflowStage.INITIALIZE.value not in completed:
        completed.append(WorkflowStage.INITIALIZE.value)
    timestamps = dict(state.get("timestamps") or {})
    timestamps["initialize_completed_at"] = _iso_now()
    return {
        "current_stage": WorkflowStage.INITIALIZE.value,
        "grievance_context": context,
        "completed_stages": completed,
        "timestamps": timestamps,
    }


def triage_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    grievance_id = state["grievance_id"]

    try:
        def _run_or_lookup_triage(db: Session, user: User) -> GrievanceTriageRecommendation | None:
            if user.role == UserRole.ADMIN.value:
                return run_grievance_triage(
                    db,
                    acting_admin=user,
                    grievance_id=grievance_id,
                    llm_gateway=runtime.llm_gateway,
                )
            return (
                db.query(GrievanceTriageRecommendation)
                .filter(GrievanceTriageRecommendation.grievance_id == grievance_id)
                .order_by(GrievanceTriageRecommendation.created_at.desc())
                .first()
            )

        record, retries = _run_with_bounded_retry(runtime, fn=_run_or_lookup_triage)
        if record is None:
            _record_stage_event(
                runtime,
                workflow_run_id=workflow_run_id,
                stage_name=WorkflowStage.TRIAGE.value,
                stage_status=WorkflowStageStatus.SKIPPED.value,
                summary="AI triage requires ADMIN role; skipped for OFFICER-initiated run.",
                started_at=started_at,
            )
            warnings = list(state.get("warnings") or [])
            warnings.append("TRIAGE_SKIPPED:ADMIN_ROLE_REQUIRED")
            completed = list(state.get("completed_stages") or [])
            completed.append(WorkflowStage.TRIAGE.value)
            return {
                "current_stage": WorkflowStage.TRIAGE.value,
                "triage_result": {"skipped": True, "reason_code": "ADMIN_ROLE_REQUIRED"},
                "warnings": warnings,
                "completed_stages": completed,
            }

        triage_summary = {
            "triage_id": record.triage_id,
            "suggested_category_id": record.effective_category_id,
            "suggested_department_id": record.effective_department_id,
            "suggested_priority": record.effective_priority,
            "confidence_score": float(record.ai_confidence),
            "requires_human_review": bool(record.requires_human_review),
            "review_status": record.review_status,
            "advisory_only": True,
        }
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.TRIAGE.value,
            stage_status=WorkflowStageStatus.COMPLETED.value,
            summary="AI triage completed (advisory only; no assignment mutated).",
            started_at=started_at,
            attempt_number=retries + 1,
            metadata={"triage_id": record.triage_id, "review_status": record.review_status},
        )
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.TRIAGE.value)
        return {
            "current_stage": WorkflowStage.TRIAGE.value,
            "triage_result": triage_summary,
            "completed_stages": completed,
            "retry_count": int(state.get("retry_count") or 0) + retries,
        }
    except Exception as exc:
        err_code, err_msg = _safe_error(exc)
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.TRIAGE.value,
            stage_status=WorkflowStageStatus.WARNING.value,
            summary=f"Triage fallback/warning: {err_msg}",
            started_at=started_at,
            error_code=err_code,
        )
        warnings = list(state.get("warnings") or [])
        warnings.append(f"TRIAGE_SKIPPED:{err_code}")
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.TRIAGE.value)
        return {
            "current_stage": WorkflowStage.TRIAGE.value,
            "triage_result": {"skipped": True, "reason_code": err_code},
            "warnings": warnings,
            "completed_stages": completed,
        }


def duplicate_detection_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    grievance_id = state["grievance_id"]

    try:
        dup_resp, retries = _run_with_bounded_retry(
            runtime,
            fn=lambda db, user: detect_duplicates_for_grievance(
                db,
                user=user,
                grievance_id=grievance_id,
            ),
        )
        candidates = [
            {
                "grievance_id": c.grievance_id,
                "similarity_score": float(c.similarity_score),
                "confidence_band": c.confidence_band,
                "matching_reasons": list(c.matching_reasons),
            }
            for c in dup_resp.candidates[:5]
        ]
        dup_summary = {
            "candidate_count": len(dup_resp.candidates),
            "candidates": candidates,
            "requires_human_review": len(dup_resp.candidates) > 0,
            "auto_merged": False,
        }
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.DUPLICATE_DETECTION.value,
            stage_status=WorkflowStageStatus.COMPLETED.value,
            summary=f"Duplicate scan found {len(dup_resp.candidates)} candidate(s) (advisory only).",
            started_at=started_at,
            attempt_number=retries + 1,
            metadata={"candidate_count": len(dup_resp.candidates)},
        )
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.DUPLICATE_DETECTION.value)
        return {
            "current_stage": WorkflowStage.DUPLICATE_DETECTION.value,
            "duplicate_result": dup_summary,
            "completed_stages": completed,
            "retry_count": int(state.get("retry_count") or 0) + retries,
        }
    except Exception as exc:
        err_code, err_msg = _safe_error(exc)
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.DUPLICATE_DETECTION.value,
            stage_status=WorkflowStageStatus.FAILED.value,
            summary=err_msg,
            started_at=started_at,
            error_code=err_code,
        )
        return {
            "current_stage": WorkflowStage.DUPLICATE_DETECTION.value,
            "failed_stage": WorkflowStage.DUPLICATE_DETECTION.value,
            "error_code": err_code,
            "safe_error_message": err_msg,
            "workflow_status": WorkflowStatus.FAILED.value,
        }


def knowledge_retrieval_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    ctx = state.get("grievance_context") or {}
    dept_id = ctx.get("department_id")
    cat_id = ctx.get("category_id")
    query_text = f"SOP policy guidance for category {cat_id or 'general'} department {dept_id or 'general'}"

    try:
        rag_resp, retries = _run_with_bounded_retry(
            runtime,
            fn=lambda db, user: execute_rag_query(
                db,
                user=user,
                payload=RagQueryRequest(
                    query=query_text,
                    department_id=dept_id,
                    category_id=cat_id,
                    top_k=5,
                ),
                llm_gateway=runtime.llm_gateway,
            ),
        )
        citations = [
            {
                "document_id": c.document_id,
                "chunk_id": c.chunk_id,
                "policy_id": c.policy_id,
                "title": c.title,
                "relevance_score": float(c.relevance_score),
            }
            for c in rag_resp.citations
        ]
        retrieval_summary = {
            "retrieval_mode": rag_resp.retrieval_mode,
            "evidence_available": not rag_resp.insufficient_evidence and len(citations) > 0,
            "insufficient_evidence": bool(rag_resp.insufficient_evidence),
            "conflicting_guidance": bool(rag_resp.conflicting_guidance),
            "citation_count": len(citations),
            "citations": citations,
        }
        warnings = list(state.get("warnings") or [])
        stage_status = WorkflowStageStatus.COMPLETED.value
        if not retrieval_summary["evidence_available"]:
            warnings.append("RAG_INSUFFICIENT_EVIDENCE")
            stage_status = WorkflowStageStatus.WARNING.value
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.KNOWLEDGE_RETRIEVAL.value,
            stage_status=stage_status,
            summary=f"Retrieved {len(citations)} authorized citation(s) via {rag_resp.retrieval_mode}.",
            started_at=started_at,
            attempt_number=retries + 1,
            metadata={"citation_count": len(citations), "mode": rag_resp.retrieval_mode},
        )
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.KNOWLEDGE_RETRIEVAL.value)
        return {
            "current_stage": WorkflowStage.KNOWLEDGE_RETRIEVAL.value,
            "retrieval_result": retrieval_summary,
            "warnings": warnings,
            "completed_stages": completed,
            "retry_count": int(state.get("retry_count") or 0) + retries,
        }
    except Exception as exc:
        err_code, err_msg = _safe_error(exc)
        warnings = list(state.get("warnings") or [])
        warnings.append(f"RAG_RETRIEVAL_ERROR:{err_code}")
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.KNOWLEDGE_RETRIEVAL.value,
            stage_status=WorkflowStageStatus.WARNING.value,
            summary=f"RAG retrieval degraded safely: {err_msg}",
            started_at=started_at,
            error_code=err_code,
        )
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.KNOWLEDGE_RETRIEVAL.value)
        return {
            "current_stage": WorkflowStage.KNOWLEDGE_RETRIEVAL.value,
            "retrieval_result": {
                "retrieval_mode": "unavailable",
                "evidence_available": False,
                "insufficient_evidence": True,
                "citation_count": 0,
                "citations": [],
                "error_code": err_code,
            },
            "warnings": warnings,
            "completed_stages": completed,
        }


def investigation_context_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    grievance_id = state["grievance_id"]

    try:
        def _build(db: Session, user: User) -> dict[str, Any]:
            grievance = db.get(Grievance, grievance_id)
            if grievance is None:
                raise HTTPException(status_code=404, detail="Grievance not found.")
            ctx, _redactions = build_grievance_context(db, user=user, grievance=grievance)
            return {
                "lifecycle_events_count": len(ctx.lifecycle_events),
                "authorized_duplicates_count": len(ctx.authorized_duplicates),
                "redactions_applied": int(ctx.redactions_applied),
                "sla_days": int(ctx.policy_sla_days),
                "reopened_count": int(ctx.reopened_count),
            }

        ctx_summary, retries = _run_with_bounded_retry(runtime, fn=_build)
        retrieval = state.get("retrieval_result") or {}
        evidence_gaps = []
        if not retrieval.get("evidence_available"):
            evidence_gaps.append("No matching authorized SOP policy chunks found.")
        if ctx_summary["lifecycle_events_count"] == 0:
            evidence_gaps.append("No prior officer status transitions recorded.")

        investigation_summary = {
            "lifecycle_events_count": ctx_summary["lifecycle_events_count"],
            "authorized_duplicates_count": ctx_summary["authorized_duplicates_count"],
            "redactions_applied": ctx_summary["redactions_applied"],
            "sla_days": ctx_summary["sla_days"],
            "reopened_count": ctx_summary["reopened_count"],
            "evidence_gaps": evidence_gaps,
            "sufficient_for_recommendation": True,
        }
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.INVESTIGATION_CONTEXT.value,
            stage_status=WorkflowStageStatus.COMPLETED.value,
            summary="Built structured investigation context separating facts, claims, and gaps.",
            started_at=started_at,
            attempt_number=retries + 1,
            metadata={"evidence_gaps": len(evidence_gaps)},
        )
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.INVESTIGATION_CONTEXT.value)
        return {
            "current_stage": WorkflowStage.INVESTIGATION_CONTEXT.value,
            "investigation_context": investigation_summary,
            "completed_stages": completed,
        }
    except Exception as exc:
        err_code, err_msg = _safe_error(exc)
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.INVESTIGATION_CONTEXT.value,
            stage_status=WorkflowStageStatus.FAILED.value,
            summary=err_msg,
            started_at=started_at,
            error_code=err_code,
        )
        return {
            "current_stage": WorkflowStage.INVESTIGATION_CONTEXT.value,
            "failed_stage": WorkflowStage.INVESTIGATION_CONTEXT.value,
            "error_code": err_code,
            "safe_error_message": err_msg,
            "workflow_status": WorkflowStatus.FAILED.value,
        }


def recommendation_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    grievance_id = state["grievance_id"]

    try:
        rec_resp, retries = _run_with_bounded_retry(
            runtime,
            fn=lambda db, user: generate_resolution_recommendation(
                db,
                user=user,
                grievance_id=grievance_id,
                payload=GenerateRecommendationRequest(top_k=5),
                llm_gateway=runtime.llm_gateway,
                embedding_service=runtime.embedding_service,
            ),
        )
        rec_status = (
            rec_resp.status.value
            if hasattr(rec_resp.status, "value")
            else str(rec_resp.status)
        )
        rec_summary = {
            "recommendation_id": rec_resp.recommendation_id,
            "review_status": rec_status,
            "recommended_action": rec_resp.recommended_next_action,
            "confidence_score": float(rec_resp.confidence),
            "insufficient_evidence": bool(rec_resp.insufficient_evidence),
            "evidence_count": len(getattr(rec_resp, "supporting_evidence", []) or []),
            "human_approved": rec_status == RecommendationStatus.APPROVED.value,
        }
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.RECOMMENDATION.value,
            stage_status=WorkflowStageStatus.COMPLETED.value,
            summary=f"Generated grounded recommendation in {rec_status} state.",
            started_at=started_at,
            attempt_number=retries + 1,
            metadata={"recommendation_id": rec_resp.recommendation_id},
        )
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.RECOMMENDATION.value)
        return {
            "current_stage": WorkflowStage.RECOMMENDATION.value,
            "recommendation_result": rec_summary,
            "completed_stages": completed,
            "retry_count": int(state.get("retry_count") or 0) + retries,
        }
    except Exception as exc:
        err_code, err_msg = _safe_error(exc)
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.RECOMMENDATION.value,
            stage_status=WorkflowStageStatus.FAILED.value,
            summary=err_msg,
            started_at=started_at,
            error_code=err_code,
        )
        return {
            "current_stage": WorkflowStage.RECOMMENDATION.value,
            "failed_stage": WorkflowStage.RECOMMENDATION.value,
            "error_code": err_code,
            "safe_error_message": err_msg,
            "workflow_status": WorkflowStatus.FAILED.value,
        }


def recommendation_gate_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    rec_info = state.get("recommendation_result") or {}
    rec_id = rec_info.get("recommendation_id")

    # Check actual DB status first; never trust a blind state flag.
    with runtime.session_factory() as db:
        rec = db.get(ResolutionRecommendation, rec_id) if rec_id else None
        db_status = rec.status if rec else None

    if db_status == RecommendationStatus.APPROVED.value:
        decisions = dict(state.get("approval_decisions") or {})
        decisions["recommendation_review"] = {"action": "APPROVED", "recommendation_id": rec_id}
        return {
            "pending_human_approval": None,
            "approval_decisions": decisions,
        }
    if db_status == RecommendationStatus.REJECTED.value:
        decisions = dict(state.get("approval_decisions") or {})
        decisions["recommendation_review"] = {"action": "REJECTED", "recommendation_id": rec_id}
        return {
            "pending_human_approval": None,
            "approval_decisions": decisions,
        }

    _record_stage_event(
        runtime,
        workflow_run_id=workflow_run_id,
        stage_name=WorkflowStage.RECOMMENDATION.value,
        stage_status=WorkflowStageStatus.WAITING_FOR_REVIEW.value,
        summary="Paused at human recommendation review gate.",
        started_at=started_at,
        metadata={"gate": WorkflowApprovalGate.RECOMMENDATION_REVIEW.value, "recommendation_id": rec_id},
    )

    resume_payload = interrupt(
        {
            "gate": WorkflowApprovalGate.RECOMMENDATION_REVIEW.value,
            "recommendation_id": rec_id,
            "message": "Officer/Admin recommendation review required before communication drafting.",
        }
    )

    # Re-verify recommendation DB status on resume!
    with runtime.session_factory() as db:
        rec = db.get(ResolutionRecommendation, rec_id) if rec_id else None
        verified_status = rec.status if rec else None

    requested_action = str((resume_payload or {}).get("action") or "").upper()
    if verified_status == RecommendationStatus.APPROVED.value:
        resolved_action = "APPROVED"
    elif verified_status == RecommendationStatus.REJECTED.value or requested_action == "REJECTED":
        resolved_action = "REJECTED"
    elif requested_action == "PROCEED_WITH_WARNINGS":
        resolved_action = "PROCEED_WITH_WARNINGS"
    else:
        raise HTTPException(
            status_code=409,
            detail=(
                "Recommendation must be APPROVED in Phase 4.10 review before resuming "
                f"communication drafting (current status: {verified_status or 'UNKNOWN'})."
            ),
        )

    decisions = dict(state.get("approval_decisions") or {})
    decisions["recommendation_review"] = {
        "action": resolved_action,
        "recommendation_id": rec_id,
        "verified_db_status": verified_status,
    }
    updated_rec = dict(rec_info)
    updated_rec["review_status"] = verified_status
    updated_rec["human_approved"] = verified_status == RecommendationStatus.APPROVED.value
    return {
        "pending_human_approval": None,
        "approval_decisions": decisions,
        "recommendation_result": updated_rec,
    }


def communication_draft_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    grievance_id = state["grievance_id"]
    lang_code = str(state.get("language") or "en").lower()
    if lang_code not in {"en", "hi", "mr"}:
        lang_code = "en"

    try:
        comm_resp, retries = _run_with_bounded_retry(
            runtime,
            fn=lambda db, user: generate_communication_draft(
                db,
                user=user,
                grievance_id=grievance_id,
                payload=GenerateCommunicationRequest(
                    communication_type=CommunicationType.STATUS_UPDATE,
                    language=CommunicationLanguage(lang_code),
                ),
                llm_gateway=runtime.llm_gateway,
            ),
        )
        comm_summary = {
            "communication_id": comm_resp.communication_id,
            "status": comm_resp.status,
            "language": comm_resp.language,
            "communication_type": comm_resp.communication_type,
            "sent": False,
        }
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.COMMUNICATION_DRAFT.value,
            stage_status=WorkflowStageStatus.COMPLETED.value,
            summary=f"Generated citizen communication draft in {comm_resp.status} state (not sent).",
            started_at=started_at,
            attempt_number=retries + 1,
            metadata={"communication_id": comm_resp.communication_id, "language": comm_resp.language},
        )
        completed = list(state.get("completed_stages") or [])
        completed.append(WorkflowStage.COMMUNICATION_DRAFT.value)
        return {
            "current_stage": WorkflowStage.COMMUNICATION_DRAFT.value,
            "communication_draft_result": comm_summary,
            "completed_stages": completed,
            "retry_count": int(state.get("retry_count") or 0) + retries,
        }
    except Exception as exc:
        err_code, err_msg = _safe_error(exc)
        _record_stage_event(
            runtime,
            workflow_run_id=workflow_run_id,
            stage_name=WorkflowStage.COMMUNICATION_DRAFT.value,
            stage_status=WorkflowStageStatus.FAILED.value,
            summary=err_msg,
            started_at=started_at,
            error_code=err_code,
        )
        return {
            "current_stage": WorkflowStage.COMMUNICATION_DRAFT.value,
            "failed_stage": WorkflowStage.COMMUNICATION_DRAFT.value,
            "error_code": err_code,
            "safe_error_message": err_msg,
            "workflow_status": WorkflowStatus.FAILED.value,
        }


def communication_gate_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    comm_info = state.get("communication_draft_result") or {}
    comm_id = comm_info.get("communication_id")

    with runtime.session_factory() as db:
        comm = db.get(CitizenCommunication, comm_id) if comm_id else None
        db_status = comm.status if comm else None

    if db_status in {"APPROVED", "SENT"}:
        decisions = dict(state.get("approval_decisions") or {})
        decisions["communication_approval"] = {"action": db_status, "communication_id": comm_id}
        return {"pending_human_approval": None, "approval_decisions": decisions}

    _record_stage_event(
        runtime,
        workflow_run_id=workflow_run_id,
        stage_name=WorkflowStage.COMMUNICATION_DRAFT.value,
        stage_status=WorkflowStageStatus.WAITING_FOR_REVIEW.value,
        summary="Paused at human communication approval gate.",
        started_at=started_at,
        metadata={"gate": WorkflowApprovalGate.COMMUNICATION_APPROVAL.value, "communication_id": comm_id},
    )

    resume_payload = interrupt(
        {
            "gate": WorkflowApprovalGate.COMMUNICATION_APPROVAL.value,
            "communication_id": comm_id,
            "message": "Officer/Admin communication approval required before workflow completion.",
        }
    )

    with runtime.session_factory() as db:
        comm = db.get(CitizenCommunication, comm_id) if comm_id else None
        verified_status = comm.status if comm else None

    requested_action = str((resume_payload or {}).get("action") or "").upper()
    if verified_status in {"APPROVED", "SENT"}:
        resolved_action = verified_status
    elif verified_status == "REJECTED" or requested_action == "REJECTED":
        resolved_action = "REJECTED"
    elif requested_action == "PROCEED_WITH_WARNINGS":
        resolved_action = "PROCEED_WITH_WARNINGS"
    else:
        raise HTTPException(
            status_code=409,
            detail=(
                "Citizen communication must be APPROVED or REJECTED in Phase 4.11 review "
                f"before resuming (current status: {verified_status or 'UNKNOWN'})."
            ),
        )

    decisions = dict(state.get("approval_decisions") or {})
    decisions["communication_approval"] = {
        "action": resolved_action,
        "communication_id": comm_id,
        "verified_db_status": verified_status,
    }
    updated_comm = dict(comm_info)
    updated_comm["status"] = verified_status
    updated_comm["sent"] = verified_status == "SENT"
    return {
        "pending_human_approval": None,
        "approval_decisions": decisions,
        "communication_draft_result": updated_comm,
    }


def completion_node(state: OrchestrationState, config: RunnableConfig) -> dict[str, Any]:
    runtime = _get_runtime(config)
    started_at = utc_now()
    workflow_run_id = state["workflow_run_id"]
    failed_stage = state.get("failed_stage")
    warnings = list(state.get("warnings") or [])

    if failed_stage:
        final_status = WorkflowStatus.FAILED.value
        summary = f"Workflow failed at stage {failed_stage}: {state.get('safe_error_message') or 'error'}."
    elif warnings:
        final_status = WorkflowStatus.COMPLETED_WITH_WARNINGS.value
        summary = (
            f"Workflow completed with {len(warnings)} warning(s). "
            "Note: workflow completion does not resolve the grievance."
        )
    else:
        final_status = WorkflowStatus.COMPLETED.value
        summary = (
            "Workflow completed all orchestration stages. "
            "Note: workflow completion does not resolve the grievance."
        )

    _record_stage_event(
        runtime,
        workflow_run_id=workflow_run_id,
        stage_name=WorkflowStage.COMPLETION.value,
        stage_status=(
            WorkflowStageStatus.FAILED.value if failed_stage else WorkflowStageStatus.COMPLETED.value
        ),
        summary=summary,
        started_at=started_at,
        error_code=state.get("error_code"),
        metadata={"final_status": final_status, "warnings_count": len(warnings)},
    )
    completed = list(state.get("completed_stages") or [])
    if not failed_stage and WorkflowStage.COMPLETION.value not in completed:
        completed.append(WorkflowStage.COMPLETION.value)
    timestamps = dict(state.get("timestamps") or {})
    timestamps["completed_at"] = _iso_now()
    return {
        "current_stage": WorkflowStage.COMPLETION.value,
        "workflow_status": final_status,
        "pending_human_approval": None,
        "completed_stages": completed,
        "timestamps": timestamps,
    }
