from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the Nano Banana 3 SaaS MVP."""

    model_config = SettingsConfigDict(
        env_prefix="",
        case_sensitive=False,
        extra="ignore",
        env_file=".env",
    )

    NANABANANA_PROVIDER: Literal["auto", "demo", "live"] = "auto"
    NANABANANA_API_KEY: str = ""
    NANABANANA_BASE_URL: str = "https://generativelanguage.googleapis.com/v1beta"
    NANABANANA_MODEL: str = "gemini-nano-banana-3"
    NANABANANA_TIMEOUT_SECONDS: float = 30.0
    NANABANANA_MAX_RETRIES: int = 2
    DATABASE_PATH: Path = Path("data/nanabanana.db")
    STORAGE_DIR: Path = Path("data/storage")
    MAX_UPLOAD_BYTES: int = 10 * 1024 * 1024  # 10 MiB
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000

    def effective_provider(self) -> Literal["demo", "live"]:
        if self.NANABANANA_PROVIDER == "demo":
            return "demo"
        if self.NANABANANA_PROVIDER == "live":
            return "live"
        return "live" if self.NANABANANA_API_KEY.strip() else "demo"

    def validate_runtime(self) -> None:
        if self.NANABANANA_PROVIDER == "live" and not self.NANABANANA_API_KEY.strip():
            raise ValueError(
                "NANABANANA_API_KEY must be set when NANABANANA_PROVIDER='live'."
            )
        if not self.NANABANANA_MODEL.strip():
            raise ValueError("NANABANANA_MODEL must be non-empty.")
        if not self.NANABANANA_BASE_URL.strip():
            raise ValueError("NANABANANA_BASE_URL must be non-empty.")
        if self.NANABANANA_TIMEOUT_SECONDS <= 0:
            raise ValueError("NANABANANA_TIMEOUT_SECONDS must be > 0.")
        if self.NANABANANA_MAX_RETRIES < 0:
            raise ValueError("NANABANANA_MAX_RETRIES must be >= 0.")
        if self.MAX_UPLOAD_BYTES <= 0:
            raise ValueError("MAX_UPLOAD_BYTES must be > 0.")
