from __future__ import annotations

import os
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings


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
