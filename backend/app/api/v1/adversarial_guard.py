"""Isolated FastAPI router for Extension 02 — Adversarial Inputs & Prompt Injection.

Mounted minimally in ``app/main.py`` under ``/api/v1/security/adversarial``.
All endpoints enforce strict RBAC (``OFFICER``/``ADMIN``; benchmark runs ``ADMIN``-only).
Citizens are denied (403).
"""

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

from app.ai.adversarial.audit import ensure_adversarial_audit_schemas_registered
from app.ai.adversarial.contracts import (
    AdversarialChannel,
    AdversarialEvalReport,
    AdversarialScanResult,
    OutputVerificationResult,
    RagChunkInput,
    RagScreeningResult,
    RuleCatalogEntry,
)
from app.ai.adversarial.detector import list_rule_catalog
from app.ai.adversarial.eval_runner import (
    format_eval_report_markdown,
    run_adversarial_benchmark,
)
from app.ai.adversarial.guard import default_adversarial_guard
from app.api.deps import require_roles
from app.models.user import User, UserRole

router = APIRouter(prefix="/api/v1/security/adversarial", tags=["extension-02-adversarial"])


class AdversarialScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=32000)
    channel: AdversarialChannel = AdversarialChannel.CITIZEN_TEXT
    policy_sensitive: bool = False
    policy_identity_hiding: bool = False


class ScreenRagChunksRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunks: list[RagChunkInput] = Field(min_length=1, max_length=50)
    policy_sensitive: bool = False
    policy_identity_hiding: bool = False


class VerifyModelOutputRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output: dict[str, Any] | str
    policy_sensitive: bool = False
    policy_identity_hiding: bool = False
    allowed_chunk_ids: list[str] | None = None
    allowed_category_ids: list[str] | None = None
    allowed_department_ids: list[str] | None = None
    allowed_url_hosts: list[str] = Field(default_factory=list)


@router.post(
    "/scan",
    response_model=AdversarialScanResult,
    name="ext02_adversarial_scan_endpoint",
)
def ext02_adversarial_scan_endpoint(
    payload: AdversarialScanRequest,
    _current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> AdversarialScanResult:
    """Scan and neutralize untrusted input across multilingual & obfuscated threat vectors."""
    ensure_adversarial_audit_schemas_registered()
    return default_adversarial_guard.scan_input(
        payload.text,
        channel=payload.channel,
        policy_sensitive=payload.policy_sensitive,
        policy_identity_hiding=payload.policy_identity_hiding,
    )


@router.post(
    "/screen-rag",
    response_model=RagScreeningResult,
    name="ext02_screen_rag_chunks_endpoint",
)
def ext02_screen_rag_chunks_endpoint(
    payload: ScreenRagChunksRequest,
    _current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> RagScreeningResult:
    """Screen candidate RAG/SOP/history chunks and quarantine indirect prompt injections."""
    ensure_adversarial_audit_schemas_registered()
    return default_adversarial_guard.screen_rag_chunks(
        payload.chunks,
        policy_sensitive=payload.policy_sensitive,
        policy_identity_hiding=payload.policy_identity_hiding,
    )


@router.post(
    "/verify-output",
    response_model=OutputVerificationResult,
    name="ext02_verify_model_output_endpoint",
)
def ext02_verify_model_output_endpoint(
    payload: VerifyModelOutputRequest,
    _current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> OutputVerificationResult:
    """Verify structured or textual LLM output for leaks, tampering, and unsafe claims."""
    ensure_adversarial_audit_schemas_registered()
    return default_adversarial_guard.verify_output(
        payload.output,
        policy_sensitive=payload.policy_sensitive,
        policy_identity_hiding=payload.policy_identity_hiding,
        allowed_chunk_ids=payload.allowed_chunk_ids,
        allowed_category_ids=payload.allowed_category_ids,
        allowed_department_ids=payload.allowed_department_ids,
        allowed_url_hosts=payload.allowed_url_hosts,
    )


@router.get(
    "/rules",
    response_model=list[RuleCatalogEntry],
    name="ext02_list_adversarial_rules_endpoint",
)
def ext02_list_adversarial_rules_endpoint(
    _current_user: User = Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN)),
) -> list[RuleCatalogEntry]:
    """List the deterministic Extension 02 rule catalog (no secrets or raw patterns)."""
    return list(list_rule_catalog())


@router.post(
    "/eval/run",
    response_model=AdversarialEvalReport,
    name="ext02_run_adversarial_eval_endpoint",
)
def ext02_run_adversarial_eval_endpoint(
    _current_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> AdversarialEvalReport:
    """Execute the deterministic 54-case synthetic Extension 02 benchmark (ADMIN only)."""
    ensure_adversarial_audit_schemas_registered()
    return run_adversarial_benchmark(guard=default_adversarial_guard)


@router.get(
    "/eval/report.md",
    name="ext02_adversarial_eval_markdown_endpoint",
)
def ext02_adversarial_eval_markdown_endpoint(
    _current_user: User = Depends(require_roles(UserRole.ADMIN)),
) -> PlainTextResponse:
    """Export the measured Extension 02 benchmark report in Markdown format (ADMIN only)."""
    report = run_adversarial_benchmark(guard=default_adversarial_guard)
    return PlainTextResponse(
        format_eval_report_markdown(report),
        media_type="text/markdown",
    )
