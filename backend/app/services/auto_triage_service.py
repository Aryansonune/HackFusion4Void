"""Phase 1 zero-friction citizen AI auto-triage service (uses existing LLMGateway)."""

from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import (
    AIGatewayError,
    AIRequest,
    AgentExecutionMetadata,
    LLMGateway,
    redact_grievance_text,
)
from app.models.audit_log import AuditAgentName
from app.models.category_master import GrievanceCategoryMaster
from app.models.policy_version import PolicyCategory
from app.services.active_policy_resolver import (
    ActivePolicyNotFoundError,
    get_active_policy_version,
)

AUTO_TRIAGE_CONFIDENCE_THRESHOLD = 0.70
_VALID_PRIORITIES = frozenset({"LOW", "MEDIUM", "HIGH", "CRITICAL"})
_PRIORITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}


class AutoTriageModelOutput(BaseModel):
    """Strict structured JSON schema expected from the existing LLMGateway."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=5, max_length=120)
    category_id: str = Field(min_length=1, max_length=32)
    priority: str = Field(min_length=3, max_length=16)
    confidence: float = Field(ge=0.0, le=1.0)


class AutoTriageRequest(BaseModel):
    """Citizen natural-language complaint input (no title or category required)."""

    model_config = ConfigDict(extra="forbid")

    complaint_text: str = Field(min_length=5, max_length=6000)
    preferred_language: str | None = Field(default=None, max_length=16)


class AutoTriageResponse(BaseModel):
    """Validated AI auto-triage response with safe manual fallback semantics."""

    model_config = ConfigDict(extra="forbid")

    auto_filled: bool
    title: str | None = None
    category_id: str | None = None
    category: str | None = None
    subcategory: str | None = None
    department_code: str | None = None
    department_name: str | None = None
    priority: str | None = None
    confidence: float = 0.0
    needs_manual_input: bool = True
    fallback_reason: str | None = None


@dataclass(frozen=True)
class _VerifiedCategory:
    category_id: str
    category: str
    subcategory: str
    department_code: str
    department_name: str
    default_priority: str
    is_protected: bool


def _load_active_categories(db: Session) -> dict[str, _VerifiedCategory]:
    """Load verified categories strictly from active PolicyVersion, else GrievanceCategoryMaster."""
    try:
        active_ver = get_active_policy_version(db)
        rows = list(
            db.scalars(
                select(PolicyCategory)
                .where(PolicyCategory.policy_version_id == active_ver.version_id)
                .order_by(PolicyCategory.category_id.asc())
            ).all()
        )
        if rows:
            return {
                r.category_id: _VerifiedCategory(
                    category_id=r.category_id,
                    category=r.category,
                    subcategory=r.subcategory,
                    department_code=r.responsible_department_id,
                    department_name=r.responsible_department,
                    default_priority=(r.default_priority or "MEDIUM").upper(),
                    is_protected=bool(r.sensitive or r.identity_hiding),
                )
                for r in rows
            }
    except ActivePolicyNotFoundError:
        pass

    master_rows = list(
        db.scalars(
            select(GrievanceCategoryMaster).order_by(GrievanceCategoryMaster.category_id.asc())
        ).all()
    )
    return {
        r.category_id: _VerifiedCategory(
            category_id=r.category_id,
            category=r.category,
            subcategory=r.subcategory,
            department_code=r.responsible_department_id,
            department_name=r.responsible_department,
            default_priority=(r.default_priority or "MEDIUM").upper(),
            is_protected=bool(r.sensitive or r.identity_hiding),
        )
        for r in master_rows
    }


def _fallback(reason: str, confidence: float = 0.0) -> AutoTriageResponse:
    return AutoTriageResponse(
        auto_filled=False,
        confidence=max(0.0, min(1.0, float(confidence))),
        needs_manual_input=True,
        fallback_reason=reason,
    )


def _validate_priority(raw_priority: str, cat: _VerifiedCategory) -> str:
    candidate = (raw_priority or "").strip().upper()
    if candidate not in _VALID_PRIORITIES:
        return cat.default_priority if cat.default_priority in _VALID_PRIORITIES else "MEDIUM"
    if cat.is_protected and _PRIORITY_RANK.get(candidate, 0) < _PRIORITY_RANK.get(
        cat.default_priority, 2
    ):
        return cat.default_priority if cat.default_priority in _VALID_PRIORITIES else "HIGH"
    return candidate


def run_auto_triage(
    db: Session,
    *,
    payload: AutoTriageRequest,
    llm_gateway: LLMGateway,
) -> AutoTriageResponse:
    """Classify a natural-language complaint safely using existing LLMGateway + DB validation."""
    cleaned_text = payload.complaint_text.strip()
    if len(cleaned_text) < 5:
        return _fallback("complaint_too_short")

    categories = _load_active_categories(db)
    if not categories:
        return _fallback("no_categories_configured")

    taxonomy_lines = "\n".join(
        f"{c.category_id} | {c.category} | {c.subcategory}" for c in categories.values()
    )
    redacted_text = redact_grievance_text(cleaned_text).redacted_text
    lang_hint = (payload.preferred_language or "auto").strip()

    prompt = (
        "Classify the citizen grievance below into exactly one category_id from the "
        "allowed list. Never invent a category_id. Generate a concise clear English title "
        "(5-80 characters), priority (LOW, MEDIUM, HIGH, or CRITICAL), and confidence (0.0-1.0).\n\n"
        f"Preferred language hint: {lang_hint}\n"
        f"Allowed categories:\n{taxonomy_lines}\n\n"
        f"Citizen complaint:\n{redacted_text}"
    )

    request = AIRequest(
        system_instruction=(
            "You are a deterministic civic grievance triage classifier. "
            "Respond only with valid JSON matching the requested schema."
        ),
        user_content=prompt,
        output_schema=AutoTriageModelOutput,
        execution=AgentExecutionMetadata(
            agent_name=AuditAgentName.CLASSIFICATION_AGENT.value,
            prompt_id="citizen_auto_triage",
            prompt_version="1.0",
        ),
        temperature=0.0,
        max_output_tokens=256,
        timeout_seconds=12.0,
    )

    try:
        ai_resp = llm_gateway.execute_structured(request)
    except (AIGatewayError, Exception):
        return _fallback("ai_provider_unavailable")

    parsed = ai_resp.output
    if not isinstance(parsed, AutoTriageModelOutput):
        return _fallback("invalid_ai_output")

    cat = categories.get(parsed.category_id.strip())
    if cat is None:
        return _fallback("invalid_category_from_ai", confidence=parsed.confidence)

    if parsed.confidence < AUTO_TRIAGE_CONFIDENCE_THRESHOLD:
        return _fallback("low_confidence", confidence=parsed.confidence)

    cleaned_title = parsed.title.strip()
    if len(cleaned_title) < 5:
        return _fallback("invalid_title_from_ai", confidence=parsed.confidence)

    validated_priority = _validate_priority(parsed.priority, cat)
    return AutoTriageResponse(
        auto_filled=True,
        title=cleaned_title[:120],
        category_id=cat.category_id,
        category=cat.category,
        subcategory=cat.subcategory,
        department_code=cat.department_code,
        department_name=cat.department_name,
        priority=validated_priority,
        confidence=round(float(parsed.confidence), 4),
        needs_manual_input=False,
        fallback_reason=None,
    )
