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
