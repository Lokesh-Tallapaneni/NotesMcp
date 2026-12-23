import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from notesmcp.bootstrap import build_service, resolve_source_names
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.storage.contract import Backend
from tests.databases import fresh_postgres_dsn


async def test_build_service_with_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    s = Settings(sqlite_path=tmp_path / "notes.db")
    svc, _ = await build_service(s)
    item = await svc.add_item(title="hi")
    assert item.title == "hi"
    await svc.cache.close()


def test_default_sources_is_all_eight(tmp_path: Path) -> None:
    """No NOTESMCP_SOURCES: every registered source (unconfigured ones as cards)."""
    env_clear = {k: v for k, v in os.environ.items() if not k.startswith("NOTESMCP_")}
    with patch.dict(os.environ, env_clear, clear=True):
        s = Settings(sqlite_path=tmp_path / "notes.db")
        names = resolve_source_names(s)
    assert set(names) == {
        "local",
        "github",
        "notion",
        "azure",
        "todoist",
        "dropbox",
        "s3",
        "gdrive",
    }
    assert len(names) == 8


def test_explicit_sources_env_honored(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOTESMCP_")} | {
        "NOTESMCP_SOURCES": "local,github"
    }
    with patch.dict(os.environ, env, clear=True):
        s = Settings(sources="local,github", sqlite_path=tmp_path / "notes.db")
        names = resolve_source_names(s)
    assert names == ["local", "github"]


async def test_an_unknown_source_stops_startup_before_a_database_is_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    s = Settings(sqlite_path=tmp_path / "notes.db", sources="local,nosuch")
    with pytest.raises(ConfigError, match="unknown source: 'nosuch'"):
        await build_service(s)
    assert not (tmp_path / "notes.db").exists()


async def test_build_service_with_postgres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, postgres_container: Any
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")
    dsn = await fresh_postgres_dsn(postgres_container)
    s = Settings(sources="local", database_url=dsn, sqlite_path=tmp_path / "unused.db")
    svc, _ = await build_service(s)
    try:
        assert svc.cache._db.backend is Backend.POSTGRES
        item = await svc.add_item(title="stored in Postgres")
        assert (await svc.get_item(item.id)).item.title == "stored in Postgres"
    finally:
        await svc.cache.close()
    assert not (tmp_path / "unused.db").exists()


async def test_a_new_server_takes_over_from_the_running_one_with_handoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, postgres_container: Any
) -> None:
    """Render starts the new version beside the old one; the old hands the database over."""
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")
    dsn = await fresh_postgres_dsn(postgres_container)

    def settings() -> Settings:
        return Settings(
            sources="local",
            database_url=dsn,
            database_handoff_wait_s=30,
            sqlite_path=tmp_path / "unused.db",
        )

    old, _ = await build_service(settings(), serving=True)
    try:
        kept = await old.add_item(title="written by the old version")
        new, _ = await build_service(settings(), serving=True)
        try:
            assert not old.cache.claim_background_work()
            assert new.cache.claim_background_work()
            assert (await new.get_item(kept.id)).item.title == "written by the old version"
            await new.add_item(title="written by the new version")
        finally:
            await new.cache.close()
    finally:
        await old.cache.close()


async def test_a_one_off_command_never_takes_the_database_from_the_running_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, postgres_container: Any
) -> None:
    """Doctor, backup and stdio cannot replace the server, so they must not pause it."""
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")
    dsn = await fresh_postgres_dsn(postgres_container)
    settings = Settings(
        sources="local",
        database_url=dsn,
        database_handoff_wait_s=30,
        sqlite_path=tmp_path / "unused.db",
    )
    server, _ = await build_service(settings, serving=True)
    try:
        with pytest.raises(ConfigError, match="another NotesMCP server is using this database"):
            await build_service(settings)
        assert server.cache.claim_background_work()
        await server.add_item(title="the server kept the database")
    finally:
        await server.cache.close()
