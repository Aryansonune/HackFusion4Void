"""Authentication endpoints for citizen registration, JWT login, current user, and password change."""

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.rate_limit import enforce_login_rate_limit, enforce_register_rate_limit
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    ChangePasswordResponse,
    CitizenRegisterRequest,
    LoginRequest,
    TokenResponse,
    UserPublicResponse,
)
from app.services.auth_service import (
    authenticate_user,
    change_user_password,
    register_citizen,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserPublicResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_citizen_endpoint(
    request: Request,
    payload: CitizenRegisterRequest,
    db: Session = Depends(get_db),
) -> UserPublicResponse:
    """Register a new CITIZEN account; elevated roles cannot be requested here."""
    enforce_register_rate_limit(request)
    user = register_citizen(db, payload)
    return UserPublicResponse.model_validate(user)


@router.post("/login", response_model=TokenResponse)
def login_endpoint(
    request: Request,
    payload: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Authenticate email/password credentials and return a signed JWT access token."""
    enforce_login_rate_limit(request, payload.email)
    user, access_token, expires_in = authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
    )
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserPublicResponse.model_validate(user),
    )


@router.get("/me", response_model=UserPublicResponse)
def read_current_user_endpoint(
    current_user: User = Depends(get_current_user),
) -> UserPublicResponse:
    """Return the authenticated user's live database profile."""
    return UserPublicResponse.model_validate(current_user)


@router.post("/change-password", response_model=ChangePasswordResponse)
def change_password_endpoint(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChangePasswordResponse:
    """Rotate the authenticated user's password and invalidate all prior tokens."""
    change_user_password(
        db,
        user=current_user,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return ChangePasswordResponse()
