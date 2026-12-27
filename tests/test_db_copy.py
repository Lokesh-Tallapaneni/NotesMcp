"""``notesmcp db copy --to <url>``: what the command opens, refuses and prints."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, ValidationError
from notesmcp.db_copy import run_db_copy
from notesmcp.desktop.instance import InstanceLock
from notesmcp.entrypoint import main
from notesmcp.storage.file_lock import FileLock
from notesmcp.storage.sqlite.driver import BACKGROUND_LOCK_SUFFIX
from tests.databases import SQLITE_DEFAULT, fresh_postgres_dsn, make_sqlite_cache


async def _seeded_file(path: Path) -> None:
    cache = make_sqlite_cache(path)
    await cache.open()
    await cache.migrate()
    await cache._db.execute(
        "INSERT INTO items (id, source, title, created_at, updated_at) "
        "VALUES ('i1', 'local', 'Pay rent', '2026-01-01', '2026-01-01')"
    )
    await cache.close()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "data" / "notes.db"))
    monkeypatch.delenv("NOTESMCP_DATABASE_URL", raising=False)
    found = Settings()
    assert found.attachments_path is not None
    found.attachments_path.mkdir(parents=True)
    (found.attachments_path / "scan.pdf").write_bytes(b"x" * 2048)
    found.agent_state_root.mkdir()
    return found


@SQLITE_DEFAULT
async def test_the_configured_database_copies_and_the_next_step_is_printed(
    settings: Settings, tmp_path: Path
) -> None:
    await _seeded_file(settings.sqlite_path)
    printed: list[str] = []
    code = await run_db_copy(
        target=f"sqlite:///{tmp_path / 'copy.db'}",
        source=None,
        force=False,
        settings=settings,
        ask=lambda _: "no",
        out=printed.append,
    )
    text = "\n".join(printed)
    assert code == 0, text
    assert "  items: 1 row\n" in text + "\n" and "every count matches" in text
    assert f"NOTESMCP_DATABASE_URL=sqlite:///{tmp_path / 'copy.db'}" in text
    assert str(settings.attachments_path) in text and "2.0 KB" in text
    assert f"move {settings.agent_state_root} beside it" in text


@SQLITE_DEFAULT
async def test_copying_a_database_onto_itself_is_refused(settings: Settings) -> None:
    await _seeded_file(settings.sqlite_path)
    with pytest.raises(ValidationError, match="same database"):
        await run_db_copy(
            target=f"sqlite:///{settings.sqlite_path}",
            source=None,
            force=False,
            settings=settings,
            ask=lambda _: "no",
            out=print,
        )


@SQLITE_DEFAULT
async def test_a_running_desktop_app_on_the_source_is_refused(
    settings: Settings, tmp_path: Path
) -> None:
    await _seeded_file(settings.sqlite_path)
    lock = InstanceLock.acquire(settings.sqlite_path.parent)
    assert lock is not None
    try:
        with pytest.raises(ConfigError, match="running"):
            await run_db_copy(
                target=f"sqlite:///{tmp_path / 'copy.db'}",
                source=None,
                force=False,
                settings=settings,
                ask=lambda _: "no",
                out=print,
            )
    finally:
        lock.release()
    assert not (tmp_path / "copy.db").exists()


@SQLITE_DEFAULT
async def test_a_server_running_on_the_sqlite_target_is_refused(
    settings: Settings, tmp_path: Path
) -> None:
    await _seeded_file(settings.sqlite_path)
    target = tmp_path / "live.db"
    await _seeded_file(target)
    server = FileLock.acquire(Path(f"{target}{BACKGROUND_LOCK_SUFFIX}"))
    assert server is not None
    try:
        with pytest.raises(ConfigError, match="server is running"):
            await run_db_copy(
                target=f"sqlite:///{target}",
                source=None,
                force=True,
                settings=settings,
                ask=lambda _: "yes",
                out=print,
            )
    finally:
        server.release()
    cache = make_sqlite_cache(target)
    await cache.open()
    try:
        assert [tuple(r) for r in await cache._db.fetch_all("SELECT id FROM items")] == [("i1",)]
    finally:
        await cache.close()


async def test_a_server_on_the_postgres_target_is_refused(
    settings: Settings, postgres_container: Any
) -> None:
    from notesmcp.storage.postgres.driver import PostgresDatabase

    await _seeded_file(settings.sqlite_path)
    dsn = await fresh_postgres_dsn(postgres_container)
    server = PostgresDatabase(dsn)
    await server.open()
    try:
        with pytest.raises(ConfigError, match="another NotesMCP server"):
            await run_db_copy(
                target=dsn, source=None, force=False, settings=settings, ask=input, out=print
            )
    finally:
        await server.close()


@SQLITE_DEFAULT
async def test_force_asks_and_a_no_leaves_the_target_alone(
    settings: Settings, tmp_path: Path
) -> None:
    await _seeded_file(settings.sqlite_path)
    await _seeded_file(tmp_path / "copy.db")
    asked: list[str] = []
    with pytest.raises(ValidationError, match="cancelled"):
        await run_db_copy(
            target=f"sqlite:///{tmp_path / 'copy.db'}",
            source=None,
            force=True,
            settings=settings,
            ask=lambda q: asked.append(q) or "no",
            out=print,
        )
    assert len(asked) == 1 and re.search(r"Delete the \d+ rows? ", asked[0]), asked


def test_the_command_line_names_db_copy(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["db", "copy", "--help"])
    out = capsys.readouterr().out
    assert "--to" in out and "--from" in out and "--force" in out
