"""Backend reverse-geocoding proxy service with bounded TTL cache and process-local 1 req/s rate limit.

Deployment note:
    This repository has no Redis or distributed cache backend configured.
    Accordingly, both the sliding-window upstream rate limiter and the rounded-coordinate
    TTL cache are **process-local** (`threading.Lock` + in-memory `OrderedDict`).
    Nominatim's aggregate 1 request/second policy is satisfied on single-worker
    deployments (`uvicorn --workers 1`). Multi-worker or multi-instance deployments
    must place a shared Redis/PostgreSQL rate limiter or reverse-proxy cache in front
    of upstream Nominatim calls.
"""

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
import math
import threading
import time
from typing import Any

from fastapi import HTTPException, status
import httpx
from pydantic import BaseModel

from app.config import settings
from app.core.rate_limit import SlidingWindowRateLimiter

OSM_ATTRIBUTION = "© OpenStreetMap contributors"


class ReverseGeocodeResponse(BaseModel):
    """Normalized reverse-geocoding response (omits provider URL and contact User-Agent)."""

    display_name: str | None = None
    place: str = ""
    street: str = ""
    block: str = ""
    locality: str = ""
    taluka: str = ""
    city: str = ""
    district: str = ""
    state: str = ""
    postcode: str = ""
    country: str = ""
    attribution: str = OSM_ATTRIBUTION
    cached: bool = False


@dataclass(slots=True)
class _CacheEntry:
    value: ReverseGeocodeResponse
    expires_at: float


class RoundedCoordinateTTLCache:
    """Thread-safe bounded LRU+TTL cache keyed by rounded (lat, lon) pairs."""

    def __init__(
        self,
        *,
        ttl_seconds: float,
        max_entries: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = float(ttl_seconds)
        self._max_entries = max(1, int(max_entries))
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[float, float], _CacheEntry] = OrderedDict()

    @staticmethod
    def key_for(lat: float, lon: float) -> tuple[float, float]:
        return (round(lat, 5), round(lon, 5))

    def get(self, key: tuple[float, float]) -> ReverseGeocodeResponse | None:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if entry.expires_at <= now:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry.value.model_copy(update={"cached": True})

    def set(self, key: tuple[float, float], value: ReverseGeocodeResponse) -> None:
        now = self._clock()
        with self._lock:
            self._entries[key] = _CacheEntry(
                value=value.model_copy(update={"cached": False}),
                expires_at=now + self._ttl_seconds,
            )
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


_cache_lock = threading.Lock()
_reverse_cache: RoundedCoordinateTTLCache | None = None
_reverse_limiter: SlidingWindowRateLimiter | None = None


def _get_cache() -> RoundedCoordinateTTLCache:
    global _reverse_cache
    with _cache_lock:
        if _reverse_cache is None:
            _reverse_cache = RoundedCoordinateTTLCache(
                ttl_seconds=settings.reverse_geocode_cache_ttl_seconds,
                max_entries=settings.reverse_geocode_cache_max_entries,
            )
        return _reverse_cache


def _get_rate_limiter() -> SlidingWindowRateLimiter:
    global _reverse_limiter
    with _cache_lock:
        if _reverse_limiter is None:
            _reverse_limiter = SlidingWindowRateLimiter(
                max_requests=settings.reverse_geocode_rate_limit_max_requests,
                window_seconds=settings.reverse_geocode_rate_limit_window_seconds,
            )
        return _reverse_limiter


def reset_reverse_geocode_state() -> None:
    """Reset process-local reverse-geocode cache and rate limiter (for tests)."""
    global _reverse_cache, _reverse_limiter
    with _cache_lock:
        _reverse_cache = None
        _reverse_limiter = None


def _first_str(mapping: dict[str, Any], *keys: str) -> str:
    for key in keys:
        val = mapping.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _normalize_nominatim_payload(data: Any) -> ReverseGeocodeResponse:
    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Invalid response from reverse-geocoding provider.",
        )
    addr = data.get("address")
    if not isinstance(addr, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Reverse-geocoding provider returned no address details.",
        )

    display_name = data.get("display_name")
    cleaned_display = display_name.strip() if isinstance(display_name, str) and display_name.strip() else None

    return ReverseGeocodeResponse(
        display_name=cleaned_display,
        place=_first_str(data, "name") or _first_str(addr, "amenity", "building", "office"),
        street=_first_str(addr, "road", "pedestrian", "path", "footway"),
        block=_first_str(addr, "city_block", "borough", "quarter", "neighbourhood"),
        locality=_first_str(
            addr,
            "suburb",
            "neighbourhood",
            "quarter",
            "residential",
            "hamlet",
            "village",
        ),
        taluka=_first_str(addr, "subdistrict", "county", "state_district"),
        city=_first_str(addr, "city", "town", "municipality", "village"),
        district=_first_str(addr, "state_district", "county"),
        state=_first_str(addr, "state"),
        postcode=_first_str(addr, "postcode"),
        country=_first_str(addr, "country"),
        attribution=OSM_ATTRIBUTION,
        cached=False,
    )


def reverse_geocode_coordinates(
    *,
    lat: float,
    lon: float,
    http_get: Callable[..., httpx.Response] | None = None,
) -> ReverseGeocodeResponse:
    """Resolve coordinates via cache, process-local 1 req/s limiter, and configured provider."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Coordinates must be finite numbers.",
        )

    cache = _get_cache()
    cache_key = RoundedCoordinateTTLCache.key_for(lat, lon)
    cached_hit = cache.get(cache_key)
    if cached_hit is not None:
        return cached_hit

    allowed, retry_after, _ = _get_rate_limiter().check_and_record_with_threshold(
        "reverse_geocode_upstream"
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Reverse-geocoding rate limit reached. Please retry shortly.",
            headers={"Retry-After": str(retry_after)},
        )

    fetcher = http_get or httpx.get
    try:
        upstream_resp = fetcher(
            settings.reverse_geocode_provider_url,
            params={
                "format": "jsonv2",
                "addressdetails": 1,
                "zoom": 18,
                "lat": f"{cache_key[0]:.5f}",
                "lon": f"{cache_key[1]:.5f}",
            },
            headers={
                "User-Agent": settings.reverse_geocode_user_agent,
                "Accept": "application/json",
            },
            timeout=settings.reverse_geocode_timeout_seconds,
        )
    except httpx.TimeoutException as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Reverse-geocoding provider timed out.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Reverse-geocoding provider is unavailable.",
        ) from exc

    if upstream_resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        retry_hdr = upstream_resp.headers.get("Retry-After", "1")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reverse-geocoding provider is temporarily rate-limited.",
            headers={"Retry-After": str(retry_hdr)},
        )
    if upstream_resp.status_code >= 400:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Reverse-geocoding provider returned an error.",
        )

    try:
        raw_json = upstream_resp.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Invalid JSON from reverse-geocoding provider.",
        ) from exc

    normalized = _normalize_nominatim_payload(raw_json)
    cache.set(cache_key, normalized)
    return normalized
