"""Reproduction for production-deployment-plan P3: Postgres is claimed but never used at runtime."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError


async def test_p3_postgres_storage_backend_is_refused_instead_of_silently_using_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOTESMCP_SOURCES", raising=False)
    settings = Settings(
        storage_backend="postgres",
        postgres_url="postgresql://u:p@db.example:5432/notes",
        sqlite_path=tmp_path / "notes.db",
    )
    with pytest.raises(ConfigError, match="SQLite"):
        await build_service(settings)
    assert not (tmp_path / "notes.db").exists(), "must fail before creating a database"


async def test_p3_default_sqlite_configuration_still_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOTESMCP_STORAGE_BACKEND", raising=False)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")
    service, _ = await build_service(Settings(sqlite_path=tmp_path / "notes.db"))
    await service.cache.close()
