from __future__ import annotations

import os
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError


def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key, raising=False)
    # Steer master-key auto-generation into the test's tmp dir so the user's
    # real ~/.config/notesmcp is never touched by the suite.
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))


@pytest.mark.asyncio
async def test_build_service_returns_aggregator_with_local_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTESMCP_SOURCES", "local")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "u.db"))
    settings = Settings()
    svc, _ = await build_service(settings)
    assert isinstance(svc, AggregatorService)
    cards = await svc.list_sources()
    assert {c.name for c in cards} == {"local"}


@pytest.mark.asyncio
async def test_back_compat_synth_from_storage_backend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "u.db"))
    settings = Settings()
    svc, _ = await build_service(settings)
    cards = await svc.list_sources()
    assert {c.name for c in cards} == {"local"}


@pytest.mark.asyncio
async def test_sources_only_does_not_emit_legacy_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Spurious warning when only NOTESMCP_SOURCES is set was a regression."""
    import logging

    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTESMCP_SOURCES", "local")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "u.db"))
    settings = Settings()
    with caplog.at_level(logging.WARNING, logger="notesmcp.bootstrap"):
        await build_service(settings)
    legacy_warnings = [r for r in caplog.records if r.message == "legacy_backend_ignored"]
    assert legacy_warnings == [], (
        "legacy_backend_ignored should NOT fire when only NOTESMCP_SOURCES is set"
    )


@pytest.mark.asyncio
async def test_both_set_raises_config_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Setting both NOTESMCP_SOURCES and NOTESMCP_STORAGE_BACKEND is a hard misconfiguration."""
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTESMCP_SOURCES", "local")
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "u.db"))
    settings = Settings()
    with pytest.raises(ConfigError, match=r"NOTESMCP_SOURCES.*NOTESMCP_STORAGE_BACKEND"):
        await build_service(settings)
