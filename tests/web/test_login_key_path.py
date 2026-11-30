"""The sign-in page names the master key file but never prints where it sits on disk."""

from __future__ import annotations

import asyncio
from pathlib import Path

from veloce import TestClient

from notesmcp.credentials.master_key import MasterKey
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _login_page(tmp_path: Path) -> str:
    svc = asyncio.run(_build_aggregator())
    key = MasterKey(value="k" * 43, source="file", path=tmp_path / "master.key")
    response = TestClient(create_app(service=svc, master_key=key)).get("/settings/login")
    assert response.status_code == 200
    return response.text


def test_sign_in_page_does_not_print_the_key_file_location(tmp_path: Path) -> None:
    assert str(tmp_path) not in _login_page(tmp_path)


def test_sign_in_page_still_says_where_the_master_key_comes_from(tmp_path: Path) -> None:
    page = _login_page(tmp_path)
    assert "NOTESMCP_MASTER_KEY" in page and "master.key" in page
