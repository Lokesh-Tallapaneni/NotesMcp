from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.trial import trial_health_check


async def test_trial_local_returns_health(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        health = await trial_health_check("local", {}, cache=cache, settings=Settings())
        assert isinstance(health.healthy, bool)
        assert health.latency_ms >= 0
    finally:
        await cache.close()


async def test_trial_unknown_source_raises(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(ConfigError):
            await trial_health_check("nope", {}, cache=cache, settings=Settings())
    finally:
        await cache.close()
