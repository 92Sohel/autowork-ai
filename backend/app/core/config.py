"""Application configuration using Pydantic Settings."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BASE_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(PROJECT_ROOT / ".env"), str(BASE_DIR / ".env")],
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_ENV: str = "development"
    APP_NAME: str = "AutoWork AI"
    SECRET_KEY: str = "dev-insecure-secret-key-change-in-production-32bytes"
    ENCRYPTION_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000,http://127.0.0.1:8000,http://localhost:8000"

    DEFAULT_ADMIN_EMAIL: str = "admin@autowork.local"
    DEFAULT_ADMIN_PASSWORD: str = "ChangeMe123!"

    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'data' / 'autowork.db').as_posix()}"

    REDIS_URL: str = "redis://localhost:6379/0"
    USE_CELERY: bool = False

    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = ""
    OLLAMA_API_KEY: str = ""
    OLLAMA_TEMPERATURE: float = 0.2
    OLLAMA_NUM_CTX: int = 8192
    OLLAMA_TIMEOUT_SECONDS: int = 120

    # Optional Free-Tier Cloud AI Provider Keys (can also be saved encrypted via dashboard UI)
    GEMINI_API_KEY: str = ""
    GROQ_API_KEY: str = ""
    OPENROUTER_API_KEY: str = ""
    MISTRAL_API_KEY: str = ""
    CEREBRAS_API_KEY: str = ""
    GITHUB_MODELS_TOKEN: str = ""
    SAMBANOVA_API_KEY: str = ""
    NVIDIA_API_KEY: str = ""

    UPLOAD_DIR: str = str(BASE_DIR / "data" / "uploads")
    MAX_UPLOAD_SIZE_MB: int = 15

    SCHEDULER_ENABLED: bool = True
    DEFAULT_DISCOVERY_INTERVAL_HOURS: int = 4

    PLAYWRIGHT_HEADLESS: bool = True
    PLAYWRIGHT_TIMEOUT_MS: int = 30000
    SCREENSHOT_DIR: str = str(BASE_DIR / "data" / "screenshots")

    SMTP_ENABLED: bool = False
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_TO_EMAIL: str = ""
    SMTP_USE_TLS: bool = True

    RESPECT_ROBOTS_TXT: bool = True
    DEFAULT_RATE_LIMIT_PER_HOUR: int = 20
    ALLOW_SAMPLE_DATA_SEED: bool = True

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")

    @property
    def sqlalchemy_database_url(self) -> str:
        """Normalize postgres:// URLs and anchor relative sqlite:///./ paths to backend/."""
        url = self.DATABASE_URL
        if url.startswith("postgres://"):
            return "postgresql+psycopg2://" + url[len("postgres://"):]
        if url.startswith("postgresql://") and "+psycopg2" not in url:
            return "postgresql+psycopg2://" + url[len("postgresql://"):]
        if url.startswith("sqlite:///./"):
            rel = url[len("sqlite:///./"):]
            return f"sqlite:///{(BASE_DIR / rel).resolve().as_posix()}"
        return url

    def ensure_dirs(self) -> None:
        Path(self.UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
        Path(self.SCREENSHOT_DIR).mkdir(parents=True, exist_ok=True)
        (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
        if self.is_sqlite:
            db_path = self.DATABASE_URL.replace("sqlite:///", "", 1)
            if db_path and db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)


@lru_cache()
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
