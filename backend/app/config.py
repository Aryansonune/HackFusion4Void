"""Application configuration for Phase 1 & Phase 2 foundation."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed environment settings loaded from environment variables or `.env`."""

    app_name: str = "Intelligent Grievance Redressal System"
    app_env: str = "development"
    cors_origins: list[str] = ["http://localhost:5173"]
    database_url: str | None = None
    dataset_dir: Path = ROOT_DIR / "data" / "synthetic"

    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
