"""Application configuration for backend API, database, and authentication."""

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
MIN_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Typed environment settings loaded from environment variables or `.env`."""

    app_name: str = "Intelligent Grievance Redressal System"
    app_env: str = "development"
    cors_origins: list[str] = ["http://localhost:5173"]
    database_url: str | None = None
    dataset_dir: Path = ROOT_DIR / "data" / "synthetic"

    jwt_secret_key: str | None = None
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=5, le=1440)

    # Single-process abuse protection & Argon2 resource bounds (not a distributed rate limiter).
    login_rate_limit_max_attempts: int = Field(default=10, ge=1, le=1000)
    login_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    login_ip_rate_limit_max_attempts: int = Field(default=30, ge=1, le=5000)
    login_ip_rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    register_rate_limit_max_attempts: int = Field(default=5, ge=1, le=1000)
    register_rate_limit_window_seconds: int = Field(default=300, ge=1, le=86400)
    rate_limit_max_keys: int = Field(default=10000, ge=10, le=100000)
    argon2_max_concurrency: int = Field(default=4, ge=1, le=32)
    argon2_acquire_timeout_seconds: float = Field(default=0.25, ge=0.01, le=10.0)
    trusted_proxy_ips: list[str] = []

    # Configurable audit retention defaults (policy defaults, not legal guarantees) & model allowlist.
    audit_log_retention_days: int = Field(default=365, ge=30, le=3650)
    audit_log_protected_retention_days: int = Field(default=2555, ge=365, le=3650)
    approved_audit_model_names: list[str] = []

    @field_validator("jwt_algorithm")
    @classmethod
    def _validate_jwt_algorithm(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized != "HS256":
            raise ValueError("Only HS256 JWT signing algorithm is permitted.")
        return normalized

    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def require_jwt_secret_key(secret_key: str | None = None) -> str:
    """Return a validated JWT signing key or raise a configuration error."""
    resolved = secret_key if secret_key is not None else settings.jwt_secret_key
    if not resolved or len(resolved.strip()) < MIN_JWT_SECRET_LENGTH:
        raise RuntimeError(
            "JWT_SECRET_KEY is not configured or is shorter than 32 characters. "
            "Set a cryptographically random JWT_SECRET_KEY in your environment or root .env file."
        )
    return resolved


settings = Settings()
