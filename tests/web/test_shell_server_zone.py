"""The shell renders the server's time zone, so a page does not need a request to learn it."""

from __future__ import annotations

import asyncio
import re

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator, client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _meta(html: str) -> str | None:
    found = re.search(r'<meta name="server-zone" content="([^"]*)">', html)
    return found.group(1) if found else None


@pytest.mark.parametrize("path", ["/today", "/upcoming", "/tasks"])
def test_every_shell_page_carries_the_zone_nav_counts_reports(
    client: TestClient,  # noqa: F811
    path: str,
) -> None:
    zone = client.get("/api/ui/nav/counts", headers=H).json()["timezone"]
    page = client.get(path, headers=H)
    assert page.status_code == 200
    assert _meta(page.text) == zone and zone


def test_the_zone_follows_the_timezone_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Asia/Kolkata")
    app_client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    assert _meta(app_client.get("/today", headers=H).text) == "Asia/Kolkata"
