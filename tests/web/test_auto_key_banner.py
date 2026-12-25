"""auto-key banner reaches every authenticated page, not just /dashboard."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.credentials.master_key import MasterKey
from notesmcp.security.trust import TrustPolicy
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _client_with_auto_master_key(tmp_path: Path) -> TestClient:
    svc = asyncio.run(_build_aggregator())
    mk = MasterKey(value="x" * 43, source="auto", path=tmp_path / "master.key")
    return TestClient(create_app(service=svc, master_key=mk))


# /today, /inbox, /source/{name} now 307-redirect into /console. The banner
# is included on the destination console/dashboard pages, which is what
# actually renders in the operator's browser after the redirect.
@pytest.mark.parametrize("path", ["/today", "/tasks", "/projects"])
def test_auto_banner_renders_on_top_level_pages(tmp_path: Path, path: str) -> None:
    client = _client_with_auto_master_key(tmp_path)
    r = client.get(path)
    assert r.status_code == 200
    assert "auto-key-banner" in r.text, (
        f"banner missing on {path} — operators on first boot would not see the warning"
    )
    assert "NotesMCP made its own master key" in r.text
    # A lasting warning is a polite status that leads to the tab where it is fixed.
    line = r.text.split("auto-key-banner", 1)[1][:300]
    assert 'role="status"' in line and 'role="alert"' not in line
    assert 'href="/settings?tab=master"' in r.text


def test_no_banner_when_master_key_source_is_env() -> None:
    """source='env' means operator explicitly configured the key — no warning needed."""
    svc = asyncio.run(_build_aggregator())
    mk = MasterKey(value="y" * 43, source="env", path=None)
    client = TestClient(create_app(service=svc, master_key=mk))
    for path in ("/today", "/tasks"):
        r = client.get(path)
        assert r.status_code == 200
        assert "auto-key-banner" not in r.text, f"banner unexpectedly present on {path}"


def test_no_banner_when_master_key_source_is_file() -> None:
    """source='file' means operator put a key on disk — no auto-gen warning."""
    svc = asyncio.run(_build_aggregator())
    mk = MasterKey(value="z" * 43, source="file", path=Path("/tmp/fake-master.key"))
    client = TestClient(create_app(service=svc, master_key=mk))
    r = client.get("/today")
    assert r.status_code == 200
    assert "auto-key-banner" not in r.text


def test_no_banner_when_master_key_not_set() -> None:
    """No MasterKey configured: don't crash, don't show banner."""
    svc = asyncio.run(_build_aggregator())
    client = TestClient(create_app(service=svc, master_key=None))
    r = client.get("/today")
    assert r.status_code == 200
    assert "auto-key-banner" not in r.text


class _RemotePolicy(TrustPolicy):
    def is_local(self, client: object | None, headers: Mapping[str, str]) -> bool:
        return False


def _remote(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:

    from notesmcp.web import app as web_app

    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "x" * 43)
    # Only the banner's own question says "another machine"; the gates still see this one.
    monkeypatch.setattr(web_app, "request_policy", lambda _conn: _RemotePolicy())
    return _client_with_auto_master_key(tmp_path)


def test_a_signed_out_visitor_from_another_machine_sees_no_banner_or_key_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    r = _remote(monkeypatch, tmp_path).get("/today")
    assert r.status_code == 200
    assert "auto-key-banner" not in r.text
    assert "master.key" not in r.text


def test_a_signed_in_owner_on_another_machine_sees_the_banner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _remote(monkeypatch, tmp_path)
    login = client.post(
        "/settings/login", data={"passphrase": "x" * 43, "next": "/"}, follow_redirects=False
    )
    assert login.status_code == 303
    r = client.get("/today")
    assert "auto-key-banner" in r.text and "master.key" in r.text
