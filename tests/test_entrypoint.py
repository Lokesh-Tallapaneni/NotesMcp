import contextlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from notesmcp import bootstrap, entrypoint
from notesmcp.security.mcp_sessions import LiveMcpSessions
from tests.databases import SQLITE_DEFAULT, assert_connections_closed, make_cache


class _FakeCache:
    def __init__(self, *_: Any, fail_migrate: bool = False, **__: Any) -> None:
        self.fail_migrate = fail_migrate
        self.closed = False

    async def open(self) -> None:
        return None

    async def migrate(self) -> None:
        if self.fail_migrate:
            raise RuntimeError("migration failed")

    async def close(self) -> None:
        self.closed = True


class _FakeService:
    def __init__(self) -> None:
        self.cache = _FakeCache()

    def start_background_sync(self) -> None:
        return None

    async def stop_background_sync(self) -> None:
        return None


class _FakeApp:
    def __init__(self, fail: bool) -> None:
        self.fail = fail

    async def mount_mcp(self, **_: Any) -> None:
        if self.fail:
            raise RuntimeError("stdin closed badly")


@pytest.mark.parametrize("fail", [False, True])
async def test_stdio_shutdown_closes_the_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fail: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    service = _FakeService()

    async def build_service(_: Any) -> tuple[_FakeService, None]:
        return service, None

    async def stdio_identity(*_: Any) -> contextlib.nullcontext[None]:
        return contextlib.nullcontext()

    monkeypatch.setattr(entrypoint, "build_service", build_service)
    monkeypatch.setattr(entrypoint, "create_app", lambda **_: _FakeApp(fail))
    monkeypatch.setattr(entrypoint, "stdio_identity", stdio_identity)
    monkeypatch.setattr(entrypoint, "mcp_mount_options", lambda _: {})
    monkeypatch.setattr(entrypoint, "configure_logging", lambda **_: None)

    with contextlib.suppress(RuntimeError):
        await entrypoint._stdio_async()
    assert service.cache.closed


class _RealCacheService(_FakeService):
    def __init__(self, path: Path) -> None:
        self.cache = make_cache(path)  # type: ignore[assignment]


def _connections(cache: Any) -> list[Any]:
    return [c for c in (cache._db._shared, cache._db._writer) if c is not None]


def _assert_closed(cache: Any, connections: list[Any]) -> None:
    assert len(connections) == 2
    assert not cache._db.is_open
    assert_connections_closed(connections)


@pytest.mark.parametrize("refuse_bind", [False, True])
def test_web_shutdown_closes_both_cache_connections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, refuse_bind: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    service = _RealCacheService(tmp_path / "u.db")
    connections: list[Any] = []

    async def build_service(_: Any, **__: Any) -> tuple[_RealCacheService, None]:
        await service.cache.open()
        connections.extend(_connections(service.cache))
        return service, None

    async def check_bind_safety(*_: Any, **__: Any) -> None:
        if refuse_bind:
            raise entrypoint.ConfigError("refused")

    class _Server:
        async def serve(self) -> None:
            return None

    class _App:
        state = SimpleNamespace(mcp_sessions=LiveMcpSessions())

        def mount_mcp(self, **_: Any) -> None:
            return None

    async def print_welcome(*_: Any) -> None:
        return None

    monkeypatch.setattr(entrypoint, "build_service", build_service)
    monkeypatch.setattr(entrypoint, "check_bind_safety", check_bind_safety)
    monkeypatch.setattr(entrypoint, "create_app", lambda **_: _App())

    async def no_supervisor(*_: Any) -> None:
        return None

    monkeypatch.setattr(entrypoint, "_start_agent_supervisor", no_supervisor)
    monkeypatch.setattr(entrypoint, "build_server", lambda *_, **__: _Server())
    monkeypatch.setattr(entrypoint, "_print_welcome", print_welcome)
    monkeypatch.setattr(entrypoint, "mcp_mount_options", lambda _: {})
    monkeypatch.setattr(entrypoint, "configure_logging", lambda **_: None)

    with contextlib.suppress(SystemExit):
        entrypoint._run_web()
    _assert_closed(service.cache, connections)


async def test_stdio_shutdown_closes_both_cache_connections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    service = _RealCacheService(tmp_path / "u.db")
    await service.cache.open()
    connections = _connections(service.cache)

    async def build_service(_: Any) -> tuple[_RealCacheService, None]:
        return service, None

    async def stdio_identity(*_: Any) -> contextlib.nullcontext[None]:
        return contextlib.nullcontext()

    monkeypatch.setattr(entrypoint, "build_service", build_service)
    monkeypatch.setattr(entrypoint, "create_app", lambda **_: _FakeApp(False))
    monkeypatch.setattr(entrypoint, "stdio_identity", stdio_identity)
    monkeypatch.setattr(entrypoint, "mcp_mount_options", lambda _: {})
    monkeypatch.setattr(entrypoint, "configure_logging", lambda **_: None)

    await entrypoint._stdio_async()
    _assert_closed(service.cache, connections)


def test_mint_key_closes_the_cache_when_migrate_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    caches: list[_FakeCache] = []

    def cache_for(*args: Any, **kwargs: Any) -> _FakeCache:
        caches.append(_FakeCache(fail_migrate=True))
        return caches[-1]

    monkeypatch.setattr(bootstrap, "cache_for", cache_for)
    with pytest.raises(RuntimeError, match="migration failed"):
        entrypoint._run_mint_key("laptop")
    assert [cache.closed for cache in caches] == [True]


@pytest.mark.parametrize(
    ("platform", "url", "refused"),
    [
        ("win32", "postgresql://u:secret@db.example.com/notes", True),
        ("linux", "postgresql://u:secret@db.example.com/notes", False),
        pytest.param("win32", None, False, marks=SQLITE_DEFAULT),
    ],
)
def test_stdio_on_windows_refuses_a_postgres_database_naming_the_bridge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str, url: str | None, refused: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    if url:
        monkeypatch.setenv("NOTESMCP_DATABASE_URL", url)
    else:
        monkeypatch.delenv("NOTESMCP_DATABASE_URL", raising=False)
    settings = entrypoint.Settings(sqlite_path=tmp_path / "notes.db")
    if not refused:
        entrypoint.check_stdio_database(settings, platform=platform)
        return
    with pytest.raises(entrypoint.ConfigError, match=r"--web.*--mcp-bridge") as caught:
        entrypoint.check_stdio_database(settings, platform=platform)
    assert "secret" not in str(caught.value)


async def test_the_stdio_server_checks_its_database_before_opening_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(entrypoint, "configure_logging", lambda **_: None)

    def refuse(_: Any) -> None:
        raise entrypoint.ConfigError("refused")

    async def build_service(_: Any) -> None:
        raise AssertionError("must refuse before opening the database")

    monkeypatch.setattr(entrypoint, "check_stdio_database", refuse)
    monkeypatch.setattr(entrypoint, "build_service", build_service)
    with pytest.raises(entrypoint.ConfigError, match="refused"):
        await entrypoint._stdio_async()
