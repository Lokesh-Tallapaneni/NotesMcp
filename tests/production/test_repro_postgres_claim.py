"""Reproduction for production-deployment-plan P3: a Postgres setting that is not the one in use."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from tests.databases import SQLITE_DEFAULT


def test_p3_the_old_postgres_setting_is_refused_naming_the_one_that_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NOTESMCP_SOURCES", raising=False)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "postgres")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "notes.db"))
    with pytest.raises(ConfigError, match="NOTESMCP_DATABASE_URL"):
        Settings()
    assert not (tmp_path / "notes.db").exists(), "must fail before creating a database"


@SQLITE_DEFAULT
async def test_p3_default_sqlite_configuration_still_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")
    service, _ = await build_service(Settings(sqlite_path=tmp_path / "notes.db"))
    try:
        assert (tmp_path / "notes.db").is_file()
        assert (await service.add_item(title="first")).title == "first"
    finally:
        await service.close()
