from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.trial import trial_health_check
from tests.databases import make_cache


async def test_trial_local_returns_health(tmp_path: Path) -> None:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        health = await trial_health_check("local", {}, cache=cache, settings=Settings())
        assert isinstance(health.healthy, bool)
        assert health.latency_ms >= 0
    finally:
        await cache.close()


async def test_trial_unknown_source_raises(tmp_path: Path) -> None:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(ConfigError):
            await trial_health_check("nope", {}, cache=cache, settings=Settings())
    finally:
        await cache.close()


@pytest.mark.parametrize("health_fails", [False, True])
async def test_the_trial_source_is_closed_afterwards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, health_fails: bool
) -> None:
    """Each Settings "Test connection" built a source with its own HTTP client and left it
    open (S7-14); it is closed whether the check answers or fails."""
    from notesmcp.sources.local.source import LocalSource

    closed: list[bool] = []
    real_close = LocalSource.close

    async def spy_close(self: LocalSource) -> None:
        closed.append(True)
        await real_close(self)

    monkeypatch.setattr(LocalSource, "close", spy_close)
    if health_fails:

        async def broken(self: LocalSource) -> None:
            raise RuntimeError("provider down")

        monkeypatch.setattr(LocalSource, "health_check", broken)
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        if health_fails:
            with pytest.raises(RuntimeError):
                await trial_health_check("local", {}, cache=cache, settings=Settings())
        else:
            await trial_health_check("local", {}, cache=cache, settings=Settings())
    finally:
        await cache.close()
    assert closed == [True]
