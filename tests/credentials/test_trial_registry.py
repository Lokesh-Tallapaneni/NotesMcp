"""The trial probe resolves sources through the shared registry."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.credentials.trial import _build_trial_source, trial_health_check


async def test_local_trial_is_healthy_and_aliases_resolve(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "t.db"))
    await cache.open()
    await cache.migrate()
    try:
        assert (
            await trial_health_check("local", {}, cache=cache, settings=Settings())
        ).healthy is True
        assert (
            await _build_trial_source("local", {}, cache=cache, settings=Settings())
        ).is_remote is False
    finally:
        await cache.close()


async def test_unknown_source_is_refused(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "t.db"))
    await cache.open()
    await cache.migrate()
    try:
        with pytest.raises(ConfigError, match="unknown source"):
            await trial_health_check("nosuch", {}, cache=cache, settings=Settings())
    finally:
        await cache.close()


def test_every_registered_source_can_be_trialled() -> None:
    from notesmcp.sources._registry import all_sources

    for entry in all_sources():
        assert hasattr(entry.cls, "from_credentials"), f"{entry.name} cannot be trialled"
