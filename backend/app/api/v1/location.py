"""Authenticated location proxy routes for Phase 2 Smart Site Location."""

from fastapi import APIRouter, Depends, Query

from app.api.deps import require_roles
from app.models.user import User, UserRole
from app.services.reverse_geocode_service import (
    ReverseGeocodeResponse,
    reverse_geocode_coordinates,
)

router = APIRouter(prefix="/api/v1/location", tags=["location"])


@router.get("/reverse", response_model=ReverseGeocodeResponse)
def reverse_geocode_endpoint(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    current_user: User = Depends(
        require_roles(UserRole.CITIZEN, UserRole.OFFICER, UserRole.ADMIN)
    ),
) -> ReverseGeocodeResponse:
    """Resolve GPS coordinates to an address via the rate-limited, cached backend proxy."""
    del current_user
    return reverse_geocode_coordinates(lat=lat, lon=lon)
