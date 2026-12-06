import contextlib
from pathlib import Path
from typing import Any

import pytest

import notesmcp.cache.unified as unified
from notesmcp import entrypoint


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
        self.cache = unified.UnifiedCache(path=str(path))  # type: ignore[assignment]


def _connection_threads(cache: Any) -> list[Any]:
    return [c._thread for c in (cache._conn, cache._writer) if c is not None]


def _assert_closed(cache: Any, threads: list[Any]) -> None:
    assert len(threads) == 2
    assert cache._conn is None and cache._writer is None
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()


@pytest.mark.parametrize("refuse_bind", [False, True])
def test_web_shutdown_closes_both_cache_connections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, refuse_bind: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    service = _RealCacheService(tmp_path / "u.db")
    threads: list[Any] = []

    async def build_service(_: Any) -> tuple[_RealCacheService, None]:
        await service.cache.open()
        threads.extend(_connection_threads(service.cache))
        return service, None

    async def check_bind_safety(*_: Any) -> None:
        if refuse_bind:
            raise entrypoint.ConfigError("refused")

    class _Server:
        async def serve(self) -> None:
            return None

    class _App:
        def mount_mcp(self, **_: Any) -> None:
            return None

    async def print_welcome(*_: Any) -> None:
        return None

    monkeypatch.setattr(entrypoint, "build_service", build_service)
    monkeypatch.setattr(entrypoint, "check_bind_safety", check_bind_safety)
    monkeypatch.setattr(entrypoint, "create_app", lambda **_: _App())
    monkeypatch.setattr(entrypoint, "build_server", lambda *_, **__: _Server())
    monkeypatch.setattr(entrypoint, "_print_welcome", print_welcome)
    monkeypatch.setattr(entrypoint, "mcp_mount_options", lambda _: {})
    monkeypatch.setattr(entrypoint, "configure_logging", lambda **_: None)

    with contextlib.suppress(SystemExit):
        entrypoint._run_web()
    _assert_closed(service.cache, threads)


async def test_stdio_shutdown_closes_both_cache_connections(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    service = _RealCacheService(tmp_path / "u.db")
    await service.cache.open()
    threads = _connection_threads(service.cache)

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
    _assert_closed(service.cache, threads)


def test_mint_key_closes_the_cache_when_migrate_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    caches: list[_FakeCache] = []

    def make_cache(*args: Any, **kwargs: Any) -> _FakeCache:
        caches.append(_FakeCache(fail_migrate=True))
        return caches[-1]

    monkeypatch.setattr(unified, "UnifiedCache", make_cache)
    with pytest.raises(RuntimeError, match="migration failed"):
        entrypoint._run_mint_key("laptop")
    assert [cache.closed for cache in caches] == [True]
