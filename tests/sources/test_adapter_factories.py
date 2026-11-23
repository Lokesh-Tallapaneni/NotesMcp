"""Registry-driven single-backend adapter construction (`bootstrap.build_adapter`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from notesmcp.bootstrap import build_adapter
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import SourceName
from notesmcp.sources._adapters import ADAPTER_FACTORIES
from notesmcp.sources._registry import all_sources, get_source

REMOTE = [e.name for e in all_sources() if e.name != SourceName.LOCAL.value]


def _settings(tmp_path: Path, **kw: Any) -> Settings:
    return Settings(
        sqlite_path=tmp_path / "n.db",
        github_cache_path=tmp_path / "gh.db",
        todoist_cache_path=tmp_path / "td.db",
        azure_cache_path=tmp_path / "az.db",
        notion_cache_path=tmp_path / "nt.db",
        blob_cache_path=tmp_path / "blob.db",
        **kw,
    )


def test_every_remote_source_has_an_adapter_factory_and_local_has_none() -> None:
    assert sorted(ADAPTER_FACTORIES) == sorted(REMOTE)
    assert get_source("local").adapter_factory is None  # type: ignore[union-attr]
    assert all(get_source(name).adapter_factory is not None for name in REMOTE)  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("backend", "missing"),
    [
        ("github", "github_token"),
        ("todoist", "todoist_token"),
        ("azure", "azure_org"),
        ("notion", "notion_token"),
        ("dropbox", "dropbox_app_key"),
        ("s3", "s3_bucket"),
        ("gdrive", "gdrive_client_id"),
    ],
)
def test_a_factory_names_the_first_missing_setting(
    tmp_path: Path, backend: str, missing: str
) -> None:
    with pytest.raises(ConfigError, match=missing):
        ADAPTER_FACTORIES[backend](_settings(tmp_path))


@pytest.mark.parametrize(
    ("backend", "kwargs", "adapter_name"),
    [
        ("github", {"github_token": "t", "github_owner": "o", "github_repo": "r"}, "GitHubAdapter"),
        ("todoist", {"todoist_token": "t"}, "TodoistAdapter"),
        (
            "azure",
            {"azure_org": "o", "azure_project": "p", "azure_token": "t"},
            "AzureDevOpsAdapter",
        ),
        ("notion", {"notion_token": "t", "notion_database_id": "d"}, "NotionAdapter"),
        (
            "dropbox",
            {"dropbox_app_key": "k", "dropbox_app_secret": "s", "dropbox_refresh_token": "r"},
            "BlobAdapter",
        ),
        (
            "s3",
            {
                "s3_bucket": "b",
                "s3_region": "r",
                "s3_access_key_id": "k",
                "s3_secret_access_key": "s",
            },
            "BlobAdapter",
        ),
        (
            "gdrive",
            {
                "gdrive_client_id": "c",
                "gdrive_client_secret": "s",
                "gdrive_refresh_token": "r",
                "gdrive_file_id": "f",
            },
            "BlobAdapter",
        ),
    ],
)
def test_a_factory_with_its_settings_builds_the_right_adapter(
    tmp_path: Path, backend: str, kwargs: dict[str, str], adapter_name: str
) -> None:
    adapter = ADAPTER_FACTORIES[backend](_settings(tmp_path, **kwargs))
    assert type(adapter).__name__ == adapter_name


async def test_build_adapter_opens_the_default_local_backend(tmp_path: Path) -> None:
    adapter = await build_adapter(_settings(tmp_path))
    try:
        assert type(adapter).__name__ == "SQLiteAdapter"
    finally:
        await adapter.close()


async def test_build_adapter_reports_a_missing_setting_for_a_remote_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(tmp_path)
    object.__setattr__(settings, "storage_backend", "github")
    with pytest.raises(ConfigError, match="github_token"):
        await build_adapter(settings)


async def test_build_adapter_rejects_an_unknown_backend(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    object.__setattr__(settings, "storage_backend", "nosuch")
    with pytest.raises(ConfigError, match="unknown storage_backend"):
        await build_adapter(settings)


async def test_the_local_source_name_is_not_a_storage_backend(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    object.__setattr__(settings, "storage_backend", "local")
    with pytest.raises(ConfigError, match="unknown storage_backend"):
        await build_adapter(settings)
