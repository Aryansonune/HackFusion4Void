"""Citizen-only API routes for Phase 4.2 multilingual text and voice conversational intake."""

import hashlib
from pathlib import Path as FsPath
import re
import uuid

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Path, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.ai import LLMGateway
from app.ai.image_analysis import (
    ADVISORY_DISCLAIMER,
    MAX_IMAGE_BYTES,
    MAX_INTAKE_IMAGES,
    analyze_evidence_image,
)
from app.ai.speech import SpeechGateway
from app.api.deps import get_db, require_roles
from app.config import ROOT_DIR, settings
from app.db.session import sqlite_write_ctx
from app.models.grievance import Grievance
from app.models.officer_workspace import GrievanceEvidence
from app.models.user import User, UserRole
from app.schemas.grievance import GrievanceCitizenResponse
from app.schemas.intake import (
    CitizenEvidenceUploadItem,
    CitizenEvidenceUploadResponse,
    IntakeConfirmSubmitRequest,
    IntakeConfirmSubmitResponse,
    IntakeDraftCreateTextRequest,
    IntakeDraftListResponse,
    IntakeDraftPatchRequest,
    IntakeDraftResponse,
    IntakeImageAnalysisItem,
    IntakeImageAnalysisResponse,
    IntakeSupportedLanguagesResponse,
    IntakeTurnCreateRequest,
)
from app.services.intake_service import (
    append_text_intake_turn,
    confirm_and_submit_intake_draft,
    create_text_intake_draft,
    get_citizen_intake_draft,
    get_llm_gateway,
    get_speech_gateway,
    handle_voice_intake,
    list_citizen_intake_drafts,
    list_supported_intake_languages,
    patch_citizen_intake_draft,
    to_intake_draft_response,
)

router = APIRouter(prefix="/api/v1/intake", tags=["intake"])


@router.get("/languages", response_model=IntakeSupportedLanguagesResponse)
def list_intake_languages_endpoint(
    current_user: User = Depends(
        require_roles(UserRole.CITIZEN, UserRole.OFFICER, UserRole.ADMIN)
    ),
) -> IntakeSupportedLanguagesResponse:
    """Return supported 10 intake languages alongside honest speech recognition status."""
    del current_user
    return list_supported_intake_languages()


@router.post(
    "/drafts",
    response_model=IntakeDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_text_intake_draft_endpoint(
    payload: IntakeDraftCreateTextRequest,
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
    llm_gateway: LLMGateway = Depends(get_llm_gateway),
) -> IntakeDraftResponse:
    """Create a new citizen-owned conversational draft from free-form text."""
    draft = create_text_intake_draft(
        db,
        citizen=current_citizen,
        payload=payload,
        llm_gateway=llm_gateway,
    )
    return to_intake_draft_response(db, draft, include_turns=True)


@router.post(
    "/drafts/voice",
    response_model=IntakeDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_voice_intake_draft_endpoint(
    audio_file: UploadFile = File(...),
    language_hint: str | None = Form(default=None, max_length=16),
    duration_seconds: float | None = Form(default=None, ge=0.0, le=600.0),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
    llm_gateway: LLMGateway = Depends(get_llm_gateway),
    speech_gateway: SpeechGateway = Depends(get_speech_gateway),
) -> IntakeDraftResponse:
    """Transcribe a citizen voice recording and initialize a structured intake draft."""
    audio_bytes = await audio_file.read(settings.speech_max_audio_bytes + 1)
    draft = handle_voice_intake(
        db,
        citizen=current_citizen,
        audio_bytes=audio_bytes,
        claimed_content_type=audio_file.content_type,
        language_hint=language_hint,
        claimed_duration_seconds=duration_seconds,
        llm_gateway=llm_gateway,
        speech_gateway=speech_gateway,
        draft_id=None,
    )
    return to_intake_draft_response(db, draft, include_turns=True)


@router.get("/drafts", response_model=IntakeDraftListResponse)
def list_intake_drafts_endpoint(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> IntakeDraftListResponse:
    """List intake drafts belonging strictly to the authenticated citizen."""
    items, total = list_citizen_intake_drafts(
        db,
        citizen_user_id=current_citizen.user_id,
        limit=limit,
        offset=offset,
    )
    return IntakeDraftListResponse(
        items=[to_intake_draft_response(db, item, include_turns=False) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/drafts/{draft_id}", response_model=IntakeDraftResponse)
def get_intake_draft_endpoint(
    draft_id: str = Path(..., min_length=1, max_length=64),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> IntakeDraftResponse:
    """Inspect a citizen-owned intake draft and all conversation turns."""
    draft = get_citizen_intake_draft(
        db,
        citizen_user_id=current_citizen.user_id,
        draft_id=draft_id,
    )
    return to_intake_draft_response(db, draft, include_turns=True)


@router.post("/drafts/{draft_id}/turns", response_model=IntakeDraftResponse)
def append_text_intake_turn_endpoint(
    payload: IntakeTurnCreateRequest,
    draft_id: str = Path(..., min_length=1, max_length=64),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
    llm_gateway: LLMGateway = Depends(get_llm_gateway),
) -> IntakeDraftResponse:
    """Append a text follow-up turn to refine an existing citizen intake draft."""
    draft = append_text_intake_turn(
        db,
        citizen=current_citizen,
        draft_id=draft_id,
        payload=payload,
        llm_gateway=llm_gateway,
    )
    return to_intake_draft_response(db, draft, include_turns=True)


@router.post("/drafts/{draft_id}/voice", response_model=IntakeDraftResponse)
async def append_voice_intake_turn_endpoint(
    draft_id: str = Path(..., min_length=1, max_length=64),
    audio_file: UploadFile = File(...),
    language_hint: str | None = Form(default=None, max_length=16),
    duration_seconds: float | None = Form(default=None, ge=0.0, le=600.0),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
    llm_gateway: LLMGateway = Depends(get_llm_gateway),
    speech_gateway: SpeechGateway = Depends(get_speech_gateway),
) -> IntakeDraftResponse:
    """Transcribe a follow-up audio turn and refine an existing citizen intake draft."""
    audio_bytes = await audio_file.read(settings.speech_max_audio_bytes + 1)
    draft = handle_voice_intake(
        db,
        citizen=current_citizen,
        audio_bytes=audio_bytes,
        claimed_content_type=audio_file.content_type,
        language_hint=language_hint,
        claimed_duration_seconds=duration_seconds,
        llm_gateway=llm_gateway,
        speech_gateway=speech_gateway,
        draft_id=draft_id,
    )
    return to_intake_draft_response(db, draft, include_turns=True)


@router.patch("/drafts/{draft_id}", response_model=IntakeDraftResponse)
def patch_intake_draft_endpoint(
    payload: IntakeDraftPatchRequest,
    draft_id: str = Path(..., min_length=1, max_length=64),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> IntakeDraftResponse:
    """Apply explicit citizen edits/corrections to a draft prior to confirmation."""
    draft = patch_citizen_intake_draft(
        db,
        citizen=current_citizen,
        draft_id=draft_id,
        payload=payload,
    )
    return to_intake_draft_response(db, draft, include_turns=True)


@router.post(
    "/drafts/{draft_id}/confirm",
    response_model=IntakeConfirmSubmitResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {
            "model": IntakeConfirmSubmitResponse,
            "description": "Idempotent replay of an already confirmed draft submission.",
        },
        409: {
            "description": "Draft already submitted with another key or Idempotency-Key payload conflict.",
        },
    },
)
def confirm_intake_draft_endpoint(
    response: Response,
    payload: IntakeConfirmSubmitRequest,
    draft_id: str = Path(..., min_length=1, max_length=64),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> IntakeConfirmSubmitResponse:
    """Explicit citizen confirmation gate submitting the draft via Phase 3 grievance workflow."""
    draft, grievance, is_replay = confirm_and_submit_intake_draft(
        db,
        citizen=current_citizen,
        draft_id=draft_id,
        idempotency_key=idempotency_key,
        payload=payload,
    )
    if is_replay:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotent-Replay"] = "true"
    return IntakeConfirmSubmitResponse(
        draft=to_intake_draft_response(db, draft, include_turns=True),
        grievance=GrievanceCitizenResponse.model_validate(grievance),
        is_idempotent_replay=is_replay,
    )


@router.post("/images/analyze", response_model=IntakeImageAnalysisResponse)
async def analyze_intake_images_endpoint(
    files: list[UploadFile] = File(...),
    description: str | None = Form(default=None, max_length=2000),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
) -> IntakeImageAnalysisResponse:
    """Analyze up to 5 citizen evidence images and return multimodal + probabilistic provenance cues."""
    _ = current_citizen
    if not files or len(files) > MAX_INTAKE_IMAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Please upload between 1 and {MAX_INTAKE_IMAGES} images.",
        )

    items: list[IntakeImageAnalysisItem] = []
    for upload in files:
        raw = await upload.read(MAX_IMAGE_BYTES + 1)
        analyzed = analyze_evidence_image(
            filename=upload.filename or "evidence.jpg",
            claimed_content_type=upload.content_type,
            data=raw,
            description=description,
        )
        items.append(
            IntakeImageAnalysisItem(
                filename=analyzed.filename,
                content_type=analyzed.content_type,
                size_bytes=analyzed.size_bytes,
                visual_summary=analyzed.visual_summary,
                detected_issue_tags=analyzed.detected_issue_tags,
                suggested_category_hint=analyzed.suggested_category_hint,
                authenticity_status=analyzed.authenticity_status,
                provenance_risk=analyzed.provenance_risk,
                confidence=analyzed.confidence,
                provenance_signals=analyzed.provenance_signals,
                advisory_note=analyzed.advisory_note,
            )
        )

    risk_rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2}
    overall_risk = max((item.provenance_risk for item in items), key=lambda r: risk_rank.get(r, 1))
    return IntakeImageAnalysisResponse(
        items=items,
        overall_provenance_risk=overall_risk,
        advisory_note=ADVISORY_DISCLAIMER,
    )


@router.post(
    "/grievances/{grievance_id}/evidence",
    response_model=CitizenEvidenceUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_citizen_grievance_evidence_endpoint(
    grievance_id: str = Path(..., min_length=1, max_length=64),
    files: list[UploadFile] = File(...),
    current_citizen: User = Depends(require_roles(UserRole.CITIZEN)),
    db: Session = Depends(get_db),
) -> CitizenEvidenceUploadResponse:
    """Persist citizen-uploaded evidence images onto an owned submitted grievance."""
    grievance = db.get(Grievance, grievance_id)
    if grievance is None or grievance.citizen_user_id != current_citizen.user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grievance not found.")
    if not files or len(files) > MAX_INTAKE_IMAGES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Please upload between 1 and {MAX_INTAKE_IMAGES} images.",
        )

    evidence_dir = (ROOT_DIR / "data" / "evidence").resolve()
    evidence_dir.mkdir(parents=True, exist_ok=True)
    uploaded_items: list[CitizenEvidenceUploadItem] = []

    with sqlite_write_ctx(db):
        for upload in files:
            raw = await upload.read(MAX_IMAGE_BYTES + 1)
            safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", FsPath(upload.filename or "evidence.jpg").name)[:120]
            analyzed = analyze_evidence_image(
                filename=safe_name,
                claimed_content_type=upload.content_type,
                data=raw,
                description=grievance.title,
            )
            evidence_id = str(uuid.uuid4())
            ext = FsPath(safe_name).suffix.lower() or ".bin"
            storage_key = f"{evidence_id}{ext}"
            target_path = evidence_dir / storage_key
            target_path.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            row = GrievanceEvidence(
                evidence_id=evidence_id,
                grievance_id=grievance.grievance_id,
                uploaded_by_user_id=current_citizen.user_id,
                original_filename=safe_name,
                content_type=analyzed.content_type,
                size_bytes=len(raw),
                storage_key=storage_key,
                sha256=digest,
                description=(
                    f"Citizen evidence ({analyzed.authenticity_status}, risk={analyzed.provenance_risk})"
                ),
            )
            db.add(row)
            uploaded_items.append(
                CitizenEvidenceUploadItem(
                    evidence_id=evidence_id,
                    file_name=safe_name,
                    content_type=analyzed.content_type,
                    file_size_bytes=len(raw),
                    authenticity_status=analyzed.authenticity_status,
                    provenance_risk=analyzed.provenance_risk,
                )
            )
        db.commit()

    return CitizenEvidenceUploadResponse(
        grievance_id=grievance.grievance_id,
        uploaded_count=len(uploaded_items),
        items=uploaded_items,
    )


@router.get("/active-schema")
def get_active_intake_schema_endpoint(
    _current_user: User = Depends(require_roles(UserRole.CITIZEN, UserRole.OFFICER, UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """Return the currently active policy version's field definitions and category requirements."""
    from sqlalchemy import select
    from app.models.policy_version import PolicyCategory
    from app.services.active_policy_resolver import (
        ActivePolicyNotFoundError,
        get_active_policy_version,
        list_active_fields,
    )

    try:
        active_ver = get_active_policy_version(db)
    except ActivePolicyNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    fields = list_active_fields(db, version=active_ver)
    categories = list(
        db.scalars(
            select(PolicyCategory)
            .where(PolicyCategory.policy_version_id == active_ver.version_id)
            .order_by(PolicyCategory.category_id.asc())
        ).all()
    )
    return {
        "version_code": active_ver.version_code,
        "fields": [
            {
                "field_id": f.field_id,
                "prompt": f.prompt,
                "type": f.field_type,
                "constraint": f.constraint_expr,
            }
            for f in fields
        ],
        "categories": [
            {
                "category_id": c.category_id,
                "responsible_department_id": c.responsible_department_id,
                "sla_days": c.sla_days,
                "required_fields": [rf.strip() for rf in (c.required_fields or "").split("|") if rf.strip()],
                "evidence_mode": c.evidence_mode,
                "escalation_hours": c.escalation_hours,
            }
            for c in categories
        ],
    }
