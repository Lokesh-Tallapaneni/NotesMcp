from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from platformdirs import user_data_dir
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


def _default_sqlite_path() -> Path:
    return Path(user_data_dir("notesmcp", appauthor=False)) / "notes.db"


def _default_timezone() -> str:
    try:
        from tzlocal import get_localzone_name

        return get_localzone_name() or "UTC"
    except Exception as e:  # pragma: no cover
        logger.warning("tzlocal detection failed: %s; falling back to UTC", e)
        return "UTC"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NOTESMCP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    storage_backend: Literal["sqlite", "postgres"] = "sqlite"
    sqlite_path: Path = Field(default_factory=_default_sqlite_path)
    postgres_url: str | None = None
    postgres_pool_min: int = 1
    postgres_pool_max: int = 10
    display_timezone: str = Field(default_factory=_default_timezone)
    web_host: str = "127.0.0.1"
    web_port: int = 8765
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"

    @field_validator("web_port")
    @classmethod
    def _port_in_range(cls, v: int) -> int:
        if not 1 <= v <= 65535:
            raise ValueError(f"web_port must be 1..65535, got {v}")
        return v

    @model_validator(mode="after")
    def _backend_credentials_present(self) -> Settings:
        if self.storage_backend == "postgres" and not self.postgres_url:
            raise ValueError(
                "storage_backend=postgres requires NOTESMCP_POSTGRES_URL "
                "(format: postgresql://user:pass@host:port/dbname or "
                "postgres://user:pass@host:port/dbname)"
            )
        if self.postgres_pool_min > self.postgres_pool_max:
            raise ValueError("postgres_pool_min must be <= postgres_pool_max")
        return self
