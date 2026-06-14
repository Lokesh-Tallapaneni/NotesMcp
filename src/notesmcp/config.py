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

    storage_backend: Literal[
        "sqlite",
        "postgres",
        "github",
        "todoist",
        "azure",
        "notion",
        "dropbox",
        "s3",
        "gdrive",
    ] = "sqlite"
    sqlite_path: Path = Field(default_factory=_default_sqlite_path)
    postgres_url: str | None = None
    postgres_pool_min: int = 1
    postgres_pool_max: int = 10
    display_timezone: str = Field(default_factory=_default_timezone)
    web_host: str = "127.0.0.1"
    web_port: int = 8765
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"
    github_token: str | None = None
    github_owner: str | None = None
    github_repo: str | None = None
    github_cache_path: Path = Field(
        default_factory=lambda: Path(user_data_dir("notesmcp", appauthor=False)) / "github_cache.db"
    )
    github_request_timeout: float = 30.0
    todoist_token: str | None = None
    todoist_cache_path: Path = Field(
        default_factory=lambda: (
            Path(user_data_dir("notesmcp", appauthor=False)) / "todoist_cache.db"
        )
    )
    todoist_request_timeout: float = 30.0
    azure_org: str | None = None
    azure_project: str | None = None
    azure_token: str | None = None
    azure_cache_path: Path = Field(
        default_factory=lambda: Path(user_data_dir("notesmcp", appauthor=False)) / "azure_cache.db"
    )
    azure_request_timeout: float = 30.0
    notion_token: str | None = None
    notion_database_id: str | None = None
    notion_cache_path: Path = Field(
        default_factory=lambda: Path(user_data_dir("notesmcp", appauthor=False)) / "notion_cache.db"
    )
    notion_request_timeout: float = 30.0
    dropbox_token: str | None = None
    dropbox_path: str = "/notesmcp.json"
    s3_bucket: str | None = None
    s3_key: str = "notesmcp.json"
    s3_region: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    gdrive_token: str | None = None
    gdrive_file_id: str | None = None
    blob_cache_path: Path = Field(
        default_factory=lambda: Path(user_data_dir("notesmcp", appauthor=False)) / "blob_cache.db"
    )
    blob_request_timeout: float = 30.0

    dashboard_stale_secs: int = 600
    dashboard_stale_task_days: int = 14

    # Multi-source aggregator
    # comma-separated; if None, synthesised from storage_backend
    sources: str | None = None
    github_login: str | None = None
    # env: NOTESMCP_GITHUB_OWNERS — comma-separated `owner` or `owner/repo`
    # values; each `owner` expands via /users/{owner}/repos. Required when
    # sources includes 'github' via the multi-source aggregator.
    github_owners: str | None = None
    notion_user_id: str | None = None
    azure_upn: str | None = None
    todoist_user_id: str | None = None

    github_stale_secs: int = 600
    notion_stale_secs: int = 1800
    azure_stale_secs: int = 300
    todoist_stale_secs: int = 600
    blob_stale_secs: int = 1800
    local_stale_secs: int = 0

    github_ratelimit_floor: int = 50
    notion_ratelimit_floor: int = 50
    azure_ratelimit_floor: int = 50
    todoist_ratelimit_floor: int = 50

    @property
    def sources_list(self) -> list[str]:
        """Resolved list of enabled source names.

        Precedence: explicit `NOTESMCP_SOURCES` > synthesised from
        `NOTESMCP_STORAGE_BACKEND`. If both are set, `NOTESMCP_SOURCES` wins.
        """
        if self.sources:
            return [s.strip() for s in self.sources.split(",") if s.strip()]
        return [self.storage_backend]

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
        if self.storage_backend == "github":
            missing = [
                name
                for name, val in (
                    ("NOTESMCP_GITHUB_TOKEN", self.github_token),
                    ("NOTESMCP_GITHUB_OWNER", self.github_owner),
                    ("NOTESMCP_GITHUB_REPO", self.github_repo),
                )
                if not val
            ]
            if missing:
                raise ValueError(f"storage_backend=github requires {', '.join(missing)}")
        if self.storage_backend == "todoist" and not self.todoist_token:
            raise ValueError("storage_backend=todoist requires NOTESMCP_TODOIST_TOKEN")
        if self.storage_backend == "azure":
            missing = [
                name
                for name, val in (
                    ("NOTESMCP_AZURE_ORG", self.azure_org),
                    ("NOTESMCP_AZURE_PROJECT", self.azure_project),
                    ("NOTESMCP_AZURE_TOKEN", self.azure_token),
                )
                if not val
            ]
            if missing:
                raise ValueError(f"storage_backend=azure requires {', '.join(missing)}")
        if self.storage_backend == "notion":
            missing = [
                name
                for name, val in (
                    ("NOTESMCP_NOTION_TOKEN", self.notion_token),
                    ("NOTESMCP_NOTION_DATABASE_ID", self.notion_database_id),
                )
                if not val
            ]
            if missing:
                raise ValueError(f"storage_backend=notion requires {', '.join(missing)}")
        if self.storage_backend == "dropbox" and not self.dropbox_token:
            raise ValueError("storage_backend=dropbox requires NOTESMCP_DROPBOX_TOKEN")
        if self.storage_backend == "s3":
            missing = [
                name
                for name, val in (
                    ("NOTESMCP_S3_BUCKET", self.s3_bucket),
                    ("NOTESMCP_S3_REGION", self.s3_region),
                    ("NOTESMCP_S3_ACCESS_KEY_ID", self.s3_access_key_id),
                    ("NOTESMCP_S3_SECRET_ACCESS_KEY", self.s3_secret_access_key),
                )
                if not val
            ]
            if missing:
                raise ValueError(f"storage_backend=s3 requires {', '.join(missing)}")
        if self.storage_backend == "gdrive":
            missing = [
                name
                for name, val in (
                    ("NOTESMCP_GDRIVE_TOKEN", self.gdrive_token),
                    ("NOTESMCP_GDRIVE_FILE_ID", self.gdrive_file_id),
                )
                if not val
            ]
            if missing:
                raise ValueError(f"storage_backend=gdrive requires {', '.join(missing)}")
        return self
