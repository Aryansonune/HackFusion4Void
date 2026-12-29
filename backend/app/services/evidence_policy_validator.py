"""Deterministic V3 evidence-mode enforcement using stored GrievancePolicyState."""

from dataclasses import dataclass
import re

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit_log import AuditActorType, AuditLog, AuditOutcome, AuditResourceType
from app.models.officer_workspace import GrievanceEvidence, OfficerCaseNote
from app.models.policy_version import GrievancePolicyState

_OFFICER_EVIDENCE_ACTION = "OFFICER_EVIDENCE_UPLOADED"

ALLOWED_EVIDENCE_STAGES = frozenset({"BEFORE", "AFTER"})

_DESC_CANONICAL_STAGE_RE = re.compile(r"^\[(BEFORE|AFTER)\](?:\s|$)")
_DESC_STAGE_PREFIX_RE = re.compile(r"^\s*(?:\[before\]|\[after\]|before\s*[:\-_]|after\s*[:\-_])", re.IGNORECASE)


@dataclass(frozen=True)
class EvidencePolicyViolationError(Exception):
    """Raised when a grievance lacks required evidence under its stored effective policy."""

    outcome_reason: str
    message: str


def validate_evidence_stage_param(evidence_stage: str | None) -> str | None:
    """Validate optional evidence stage marker ('BEFORE' or 'AFTER')."""
    if evidence_stage is None:
        return None
    cleaned = evidence_stage.strip().upper()
    if not cleaned:
        return None
    if cleaned not in ALLOWED_EVIDENCE_STAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="evidence_stage must be 'BEFORE' or 'AFTER'.",
        )
    return cleaned


def _detect_description_stage_prefix(description: str | None) -> str | None:
    if not description:
        return None
    match = _DESC_STAGE_PREFIX_RE.search(description)
    if not match:
        return None
    token = match.group(0).strip().lstrip("[").split("]")[0].split(":")[0].split("-")[0].split("_")[0]
    upper = token.strip().upper()
    return upper if upper in ALLOWED_EVIDENCE_STAGES else None


def format_evidence_description(
    description: str | None,
    evidence_stage: str | None,
) -> str | None:
    """Prefix description with canonical [BEFORE] or [AFTER] tag only from explicit stage."""
    cleaned_desc = description.strip() if description and description.strip() else ""
    existing_prefix = _detect_description_stage_prefix(cleaned_desc)
    if evidence_stage is None:
        if existing_prefix is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Description cannot include a '{existing_prefix}' stage prefix without "
                    "specifying evidence_stage explicitly."
                ),
            )
        return cleaned_desc[:500] if cleaned_desc else None
    tag = f"[{evidence_stage}]"
    if existing_prefix is not None and existing_prefix != evidence_stage:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"evidence_stage '{evidence_stage}' conflicts with description tag "
                f"'{existing_prefix}'."
            ),
        )
    if _DESC_CANONICAL_STAGE_RE.match(cleaned_desc) and existing_prefix == evidence_stage:
        return cleaned_desc[:500]
    combined = f"{tag} {cleaned_desc}".strip() if cleaned_desc else tag
    return combined[:500]


def parse_evidence_stage(
    description: str | None,
    original_filename: str | None = None,  # noqa: ARG001 - filename is intentionally never trusted
) -> str | None:
    """Return canonical evidence stage ('BEFORE' or 'AFTER') strictly from tagged description."""
    if not description:
        return None
    match = _DESC_CANONICAL_STAGE_RE.match(description)
    return match.group(1) if match else None


def _load_verified_evidence_stages(
    db: Session,
    grievance_id: str,
) -> dict[tuple[str, int], set[str]]:
    """Load immutable audit-proven (sha256, size_bytes) -> {evidence_stage} mappings."""
    audit_rows = list(
        db.scalars(
            select(AuditLog).where(
                AuditLog.action == _OFFICER_EVIDENCE_ACTION,
                AuditLog.outcome == AuditOutcome.SUCCESS.value,
                AuditLog.actor_type == AuditActorType.OFFICER.value,
                AuditLog.resource_type == AuditResourceType.GRIEVANCE.value,
                AuditLog.resource_id == grievance_id,
            )
        ).all()
    )
    verified: dict[tuple[str, int], set[str]] = {}
    for entry in audit_rows:
        meta = entry.metadata_json if isinstance(entry.metadata_json, dict) else {}
        stage = meta.get("evidence_stage")
        sha = meta.get("sha256")
        size = meta.get("size_bytes")
        if (
            isinstance(stage, str)
            and stage in ALLOWED_EVIDENCE_STAGES
            and isinstance(sha, str)
            and len(sha) == 64
            and isinstance(size, int)
            and not isinstance(size, bool)
            and size > 0
        ):
            verified.setdefault((sha, size), set()).add(stage)
    return verified


def enforce_resolution_evidence_policy(
    db: Session,
    *,
    grievance_id: str,
    officer_user_id: str,
    inline_internal_note: str | None,
) -> str | None:
    """Enforce grievance-specific effective_evidence_mode prior to RESOLVED transition.

    Reads strictly from the grievance's stored GrievancePolicyState — never the global ACTIVE policy.
    Returns the enforced mode string, or None when no evidence mode applies (V1/V2/legacy).
    """
    state = db.get(GrievancePolicyState, grievance_id)
    if state is None:
        return None

    raw_mode = (state.effective_evidence_mode or "").strip()
    if not raw_mode:
        return None

    mode = raw_mode.lower()
    if mode == "before_after":
        rows = list(
            db.scalars(
                select(GrievanceEvidence).where(GrievanceEvidence.grievance_id == grievance_id)
            ).all()
        )
        verified_stages = _load_verified_evidence_stages(db, grievance_id)
        before_items: list[GrievanceEvidence] = []
        after_items: list[GrievanceEvidence] = []
        for row in rows:
            stage = parse_evidence_stage(row.description)
            if stage is None:
                continue
            proven = verified_stages.get((row.sha256, row.size_bytes), set())
            if stage not in proven:
                continue
            if stage == "BEFORE":
                before_items.append(row)
            elif stage == "AFTER":
                after_items.append(row)

        if not before_items or not after_items:
            missing_parts = []
            if not before_items:
                missing_parts.append("BEFORE")
            if not after_items:
                missing_parts.append("AFTER")
            raise EvidencePolicyViolationError(
                outcome_reason="evidence_mode_before_after_required",
                message=(
                    f"Policy {state.effective_policy_version_code} requires paired before_after "
                    f"evidence before resolving this grievance (missing: {', '.join(missing_parts)})."
                ),
            )

        has_distinct_pair = any(
            b.evidence_id != a.evidence_id and b.sha256 != a.sha256
            for b in before_items
            for a in after_items
        )
        if not has_distinct_pair:
            raise EvidencePolicyViolationError(
                outcome_reason="evidence_mode_before_after_duplicate",
                message=(
                    f"Policy {state.effective_policy_version_code} requires distinct BEFORE and "
                    "AFTER evidence files (duplicate content cannot satisfy both stages)."
                ),
            )
        return "before_after"

    if mode == "officer_note":
        if inline_internal_note is not None and len(inline_internal_note.strip()) >= 3:
            return "officer_note"
        notes = list(
            db.scalars(
                select(OfficerCaseNote).where(
                    OfficerCaseNote.grievance_id == grievance_id,
                    OfficerCaseNote.officer_user_id == officer_user_id,
                )
            ).all()
        )
        has_valid_note = any(len((n.content or "").strip()) >= 3 for n in notes)
        if not has_valid_note:
            raise EvidencePolicyViolationError(
                outcome_reason="evidence_mode_officer_note_required",
                message=(
                    f"Policy {state.effective_policy_version_code} requires an officer work note "
                    "(inline internal_note or saved officer case note) before resolving this grievance."
                ),
            )
        return "officer_note"

    raise EvidencePolicyViolationError(
        outcome_reason="unsupported_evidence_mode",
        message=(
            f"Unsupported effective_evidence_mode '{raw_mode}' on grievance policy state "
            f"({state.effective_policy_version_code})."
        ),
    )
