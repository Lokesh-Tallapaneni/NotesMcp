"""Settings lists the apps connected through OAuth, and ends them."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.config import Settings
from notesmcp.security.settings_store import AppSettings
from notesmcp.web import state as app_state
from notesmcp.web.app import create_app
from tests.oauth_helpers import RESOURCE
from tests.web.conftest import _TEST_PASSPHRASE, _build_aggregator
from tests.web.test_oauth_flow import (  # noqa: F401
    APPS,
    Site,
    _code,
    _hello,
    _refresh,
    _register,
    _sign_in,
    _trade,
    owner,
    site,
)

H = {"X-Requested-With": "NotesMCP"}


def _connect(c: TestClient, **limits: Any) -> tuple[str, dict[str, Any]]:
    client_id = _register(c)["client_id"]
    return client_id, _trade(c, client_id, _code(c, client_id, **limits)).json()


def test_the_list_shows_the_app_and_api_keys_does_not(owner: Site) -> None:  # noqa: F811
    c, svc = owner
    acme = asyncio.run(svc.create_project("Acme"))
    _connect(c, label="Claude", scope="write", projects=[{"project_id": acme.id, "access": "read"}])
    listed = c.get(APPS).json()
    (app,) = listed["items"]
    assert (app["name"], app["return_to"], app["scope"]) == ("Claude", "claude.ai", "write")
    assert (app["reach"], app["works"]) == ("Acme (read)", True)
    assert (listed["address"], listed["off_reason"]) == (RESOURCE, None)
    assert c.get("/api/v1/api-keys").json()["items"] == []
    connected = c.get("/api/v1/api-keys/connected").json()["items"]
    assert [k["label"] for k in connected] == ["Claude"]


def test_disconnect_stops_the_next_call(owner: Site) -> None:  # noqa: F811
    c, _ = owner
    client_id, tokens = _connect(c)
    assert _hello(c, tokens["access_token"]) == 200
    (app,) = c.get(APPS).json()["items"]
    gone = c.delete(f"{APPS}/{app['id']}", headers=H)
    assert gone.status_code == 204, gone.text
    assert _hello(c, tokens["access_token"]) == 401
    assert _refresh(c, client_id, tokens["refresh_token"]).json()["error"] == "invalid_grant"
    assert c.get(APPS).json()["items"] == []
    assert c.delete(f"{APPS}/{app['id']}", headers=H).status_code == 404


def test_its_limits_are_edited_like_a_keys(owner: Site) -> None:  # noqa: F811
    c, _ = owner
    _connect(c)
    (app,) = c.get(APPS).json()["items"]
    r = c.patch(
        f"/api/v1/api-keys/{app['key_prefix']}/fence",
        json={"projects": [], "action_groups": ["comments"]},
    )
    assert r.status_code == 200, r.text
    assert c.get(APPS).json()["items"][0]["reach"] == "2 action groups"


@pytest.mark.parametrize("url", [None, "http://n.example", "https://n.example/notes"])
def test_off_says_why(monkeypatch: pytest.MonkeyPatch, url: str | None) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _TEST_PASSPHRASE)
    svc = asyncio.run(_build_aggregator())
    c = TestClient(create_app(service=svc, settings=Settings(public_url=url)))
    _sign_in(c, "/settings")
    answer = c.get(APPS).json()
    assert answer["address"] is None
    assert "https" in answer["off_reason"]


def test_an_ip_allowlist_is_named_while_apps_can_sign_in(
    owner: Site,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c, _ = owner
    assert c.get(APPS).json()["allowlist_note"] is None

    class Limited:
        async def snapshot(self) -> AppSettings:
            return AppSettings(allowed_ips=("203.0.113.7",))

    # Only the route's view of the setting: the gate itself would refuse the test client.
    monkeypatch.setattr(app_state, "settings_store", lambda _: Limited())
    assert "allowed addresses" in c.get(APPS).json()["allowlist_note"]
