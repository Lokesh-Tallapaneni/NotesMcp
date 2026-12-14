"""A startup that fails leaves nothing open, so the process exits instead of hanging."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from notesmcp import bootstrap
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError


async def test_an_unknown_source_fails_before_the_database_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    monkeypatch.setenv("NOTESMCP_SOURCES", "nosuch")
    settings = Settings(sqlite_path=tmp_path / "notes.db")
    with pytest.raises(ConfigError, match="nosuch"):
        await bootstrap.build_service(settings)
    assert not (tmp_path / "notes.db").exists()


async def test_a_failure_after_the_cache_opens_closes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    opened: list[UnifiedCache] = []
    real_open = UnifiedCache.open

    async def tracking_open(self: UnifiedCache) -> None:
        opened.append(self)
        await real_open(self)

    async def failing_build(**kwargs: object) -> None:
        raise ConfigError("a source could not be built")

    monkeypatch.setattr(UnifiedCache, "open", tracking_open)
    monkeypatch.setattr(bootstrap, "build_sources", failing_build)
    with pytest.raises(ConfigError, match="could not be built"):
        await bootstrap.build_service(Settings(sqlite_path=tmp_path / "notes.db"))
    assert len(opened) == 1 and not opened[0]._db.is_open


def test_the_server_exits_on_a_startup_config_error(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOTESMCP_")} | {
        "NOTESMCP_CONFIG_DIR": str(tmp_path / "_cfg"),
        "NOTESMCP_SQLITE_PATH": str(tmp_path / "notes.db"),
        "NOTESMCP_SOURCES": "nosuch",
    }
    run = subprocess.run(
        [sys.executable, "-c", "from notesmcp.entrypoint import main; main()", "--web"],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert run.returncode != 0
    assert "nosuch" in run.stderr
