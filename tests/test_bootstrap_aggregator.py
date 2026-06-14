from __future__ import annotations

import os
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings


def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key, raising=False)


@pytest.mark.asyncio
async def test_build_service_returns_aggregator_with_local_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clean_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_SOURCES", "local")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "u.db"))
    settings = Settings()
    svc = await build_service(settings)
    assert isinstance(svc, AggregatorService)
    cards = await svc.list_sources()
    assert {c.name for c in cards} == {"local"}


@pytest.mark.asyncio
async def test_back_compat_synth_from_storage_backend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clean_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "u.db"))
    settings = Settings()
    svc = await build_service(settings)
    cards = await svc.list_sources()
    assert {c.name for c in cards} == {"local"}


@pytest.mark.asyncio
async def test_sources_only_does_not_emit_legacy_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Spurious warning when only NOTESMCP_SOURCES is set was a regression."""
    import logging

    _clean_env(monkeypatch)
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
async def test_both_set_emits_legacy_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """When both env vars are set the warning SHOULD fire."""
    import logging

    _clean_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_SOURCES", "local")
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "u.db"))
    settings = Settings()
    with caplog.at_level(logging.WARNING, logger="notesmcp.bootstrap"):
        await build_service(settings)
    legacy_warnings = [r for r in caplog.records if r.message == "legacy_backend_ignored"]
    assert len(legacy_warnings) == 1
