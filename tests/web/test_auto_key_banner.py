"""auto-key banner reaches every authenticated page, not just /dashboard."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.credentials.master_key import MasterKey
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _client_with_auto_master_key(tmp_path: Path) -> TestClient:
    svc = asyncio.run(_build_aggregator())
    mk = MasterKey(value="x" * 43, source="auto", path=tmp_path / "master.key")
    return TestClient(create_app(service=svc, master_key=mk))


# /today, /inbox, /source/{name} now 307-redirect into /console. The banner
# is included on the destination console/dashboard pages, which is what
# actually renders in the operator's browser after the redirect.
@pytest.mark.parametrize("path", ["/console", "/dashboard"])
def test_auto_banner_renders_on_top_level_pages(tmp_path: Path, path: str) -> None:
    client = _client_with_auto_master_key(tmp_path)
    r = client.get(path)
    assert r.status_code == 200
    assert "auto-key-banner" in r.text, (
        f"banner missing on {path} — operators on first boot would not see the warning"
    )
    assert "Auto-generated master key in use" in r.text


def test_no_banner_when_master_key_source_is_env() -> None:
    """source='env' means operator explicitly configured the key — no warning needed."""
    svc = asyncio.run(_build_aggregator())
    mk = MasterKey(value="y" * 43, source="env", path=None)
    client = TestClient(create_app(service=svc, master_key=mk))
    for path in ("/console", "/dashboard"):
        r = client.get(path)
        assert r.status_code == 200
        assert "auto-key-banner" not in r.text, f"banner unexpectedly present on {path}"


def test_no_banner_when_master_key_source_is_file() -> None:
    """source='file' means operator put a key on disk — no auto-gen warning."""
    svc = asyncio.run(_build_aggregator())
    mk = MasterKey(value="z" * 43, source="file", path=Path("/tmp/fake-master.key"))
    client = TestClient(create_app(service=svc, master_key=mk))
    r = client.get("/console")
    assert r.status_code == 200
    assert "auto-key-banner" not in r.text


def test_no_banner_when_master_key_not_set() -> None:
    """Pure ItemService / no MasterKey configured: don't crash, don't show banner."""
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc, master_key=None))
    r = client.get("/console")
    assert r.status_code == 200
    assert "auto-key-banner" not in r.text
