"""Handlers reach app.state through web/state.py, never by string key."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"


def test_no_handler_reads_app_state_by_string_key() -> None:
    offenders = []
    for path in WEB.rglob("*.py"):
        if path.name == "state.py":
            continue
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r'getattr\(\s*[\w.]*app\.state\s*,\s*"', text):
            offenders.append(f"{path.name}: {match.group(0)}")
    assert not offenders, offenders


def test_state_accessors_return_the_configured_values(client: TestClient) -> None:  # noqa: F811
    from notesmcp.web import state

    class Req:
        app = client.app

    assert state.templates(Req()) is client.app.state.templates  # type: ignore[arg-type]
    assert state.master_key(Req()) is None  # type: ignore[arg-type]
    assert state.settings_store(Req()) is not None  # type: ignore[arg-type]


@pytest.mark.parametrize("key", ["service", "settings", "templates", "wake_registry", "bg_tasks"])
def test_create_app_initialises_every_key_eagerly(client: TestClient, key: str) -> None:  # noqa: F811
    assert key in client.app.state
    assert "bg_semaphore" in client.app.state
