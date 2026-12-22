"""Citizen-only API routes for Phase 4.2 multilingual text and voice conversational intake."""

from fastapi import APIRouter, Depends, File, Form, Header, Path, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.ai import LLMGateway
from app.ai.speech import SpeechGateway
from app.api.deps import get_db, require_roles
from app.config import settings
from app.models.user import User, UserRole
from app.schemas.grievance import GrievanceCitizenResponse
from app.schemas.intake import (
    IntakeConfirmSubmitRequest,
    IntakeConfirmSubmitResponse,
    IntakeDraftCreateTextRequest,
    IntakeDraftListResponse,
    IntakeDraftPatchRequest,
    IntakeDraftResponse,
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
