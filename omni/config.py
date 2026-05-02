"""Application settings.

Loaded once at import time. All other modules import `settings` from here.
"""
from __future__ import annotations

from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    DATABASE_URL: str = "postgresql+psycopg://postgres:omni@localhost:5432/omni"
    JWT_SECRET: str = "change-me-32-chars-random-string-here"
    JWT_ALGORITHM: str = "HS256"
    JWT_TTL_MINUTES: int = 60
    ENV: str = "dev"
    LOG_LEVEL: str = "INFO"

    # Phase 2 (optional, ignored in skeleton)
    OBJECT_STORAGE: Optional[str] = None
    REDIS_URL: Optional[str] = None
    ANTHROPIC_API_KEY: Optional[str] = None
    SSO_PROVIDER: Optional[str] = None
    SCIM_TOKEN: Optional[str] = None

    @property
    def is_dev(self) -> bool:
        return self.ENV == "dev"


settings = Settings()
