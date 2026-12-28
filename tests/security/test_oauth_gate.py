"""The key gate takes an app's OAuth token on /mcp, and says where to sign in when it refuses."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from veloce import LiveServer

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.mcp_surface import http_mcp_options
from notesmcp.security import api_keys as ak
from notesmcp.security.oauth import OAuthAddress, oauth_address
from notesmcp.security.settings_store import AppSettings
from notesmcp.web.app import create_app
from tests.oauth_helpers import METADATA_URL, PUBLIC_URL, RESOURCE, connect_app
from tests.security.test_mcp_identity import _call_tool, _open_session
from tests.web.conftest import _build_aggregator

_PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
_ACCEPT = {"Accept": "application/json, text/event-stream"}
_CHALLENGE = f'Bearer resource_metadata="{METADATA_URL}"'
Live = tuple[LiveServer, AggregatorService]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _serve(**settings: Any) -> AsyncIterator[Live]:
    svc = await _build_aggregator()
    cfg = Settings(**settings)
    app = create_app(service=svc, settings=cfg)
    app.mount_mcp(transport="http", path="/mcp", **http_mcp_options(cfg, app.state.mcp_sessions))
    async with LiveServer(app) as server:
        yield server, svc


@pytest.fixture
async def live() -> AsyncIterator[Live]:
    """OAuth on, and a key asked from everyone, as for a caller from another computer."""
    async for pair in _serve(public_url=PUBLIC_URL, require_auth=True):
        yield pair


@pytest.fixture
async def without_address() -> AsyncIterator[Live]:
    async for pair in _serve(require_auth=True):
        yield pair


@pytest.mark.parametrize(
    ("public_url", "resource"),
    [
        ("https://n.example", "https://n.example/mcp"),
        ("https://n.example/", "https://n.example/mcp"),
        ("https://n.example:8443", "https://n.example:8443/mcp"),
        (None, None),
        ("", None),
        ("http://n.example", None),
        ("https://n.example/notes", None),
        ("https://user@example.com", None),
    ],
)
def test_oauth_address(public_url: str | None, resource: str | None) -> None:
    found = oauth_address(public_url)
    assert (found.resource if found else None) == resource


def test_oauth_address_names_the_metadata_document() -> None:
    assert oauth_address(PUBLIC_URL) == OAuthAddress(
        issuer=PUBLIC_URL, resource=RESOURCE, metadata_url=METADATA_URL
    )


async def _refusal(live: Live, case: str, path: str) -> tuple[int, str, str | None]:
    server, svc = live
    headers = dict(_ACCEPT)
    if case != "no keys":
        await ak.mint(svc.cache, label="exists")
    if case == "invalid key":
        headers |= _bearer("nmcp_abcdefgh.nope")
    if case == "invalid token":
        headers |= _bearer("nope")
    if case == "expired token":
        _, token = await connect_app(svc.cache, lasts=timedelta(seconds=-1))
        headers |= _bearer(token)
    if path == "/mcp":
        r = await server.post(path, json=_PING, headers=headers)
    else:
        r = await server.get(path, headers=headers)
    return r.status_code, r.json()["code"], r.headers.get("www-authenticate")


_REFUSALS = [
    ("missing", "missing_api_key"),
    ("invalid key", "invalid_api_key"),
    ("invalid token", "invalid_api_key"),
    ("expired token", "invalid_api_key"),
    ("no keys", "no_api_keys"),
]


@pytest.mark.parametrize(("case", "code"), _REFUSALS)
async def test_every_mcp_refusal_says_where_to_sign_in(live: Live, case: str, code: str) -> None:
    assert await _refusal(live, case, "/mcp") == (401, code, _CHALLENGE)


@pytest.mark.parametrize(("case", "code"), _REFUSALS)
async def test_api_refusals_offer_no_oauth(live: Live, case: str, code: str) -> None:
    assert await _refusal(live, case, "/api/v1/sources") == (401, code, None)


async def test_without_a_public_address_a_refusal_offers_no_oauth(without_address: Live) -> None:
    assert await _refusal(without_address, "missing", "/mcp") == (401, "missing_api_key", None)


async def test_oauth_token_is_refused_on_the_api(live: Live) -> None:
    server, svc = live
    _, token = await connect_app(svc.cache)
    r = await server.get("/api/v1/sources", headers=_bearer(token))
    assert r.status_code == 401


async def test_oauth_token_acts_as_its_key(live: Live) -> None:
    server, svc = live
    prefix, token = await connect_app(svc.cache, scope="read")
    session = await _open_session(server, _bearer(token))
    me = await _call_tool(server, session, "get_current_agent")
    assert (me["prefix"], me["scope"], me["kind"]) == (prefix, "read", "agent")
    key = await ak.load_active(svc.cache, prefix)
    assert key is not None and key.last_used_at is not None


async def test_a_bearer_key_still_works_beside_oauth(live: Live) -> None:
    server, svc = live
    minted = await ak.mint(svc.cache, label="bot")
    session = await _open_session(server, _bearer(minted.token))
    me = await _call_tool(server, session, "get_current_agent")
    assert me["prefix"] == minted.prefix


async def test_a_token_for_another_address_is_refused(live: Live) -> None:
    server, svc = live
    _, token = await connect_app(svc.cache, resource="https://old.example/mcp")
    r = await server.post("/mcp", json=_PING, headers=_ACCEPT | _bearer(token))
    assert r.status_code == 401


async def test_revoking_the_key_stops_the_next_call(live: Live) -> None:
    server, svc = live
    prefix, token = await connect_app(svc.cache)
    headers = await _open_session(server, _bearer(token))
    assert (await server.post("/mcp", json=_PING, headers=headers)).status_code == 200
    await ak.revoke(svc.cache, prefix=prefix)
    assert (await server.post("/mcp", json=_PING, headers=headers)).status_code == 401


async def test_connection_whose_projects_are_gone_is_refused(live: Live) -> None:
    server, svc = live
    acme = await svc.create_project("Acme")
    _, token = await connect_app(svc.cache, projects=[(acme.id, "write")])
    headers = await _open_session(server, _bearer(token))
    assert (await server.post("/mcp", json=_PING, headers=headers)).status_code == 200
    async with svc.cache.transaction() as db:
        await db.execute("DELETE FROM projects WHERE id = ?", (acme.id,))
    assert (await server.post("/mcp", json=_PING, headers=headers)).status_code == 401


async def test_oauth_paths_skip_the_session_but_not_the_ip_allowlist() -> None:
    remote = {"X-Forwarded-For": "203.0.113.9"}
    form = {"grant_type": "refresh_token", "client_id": "nobody", "refresh_token": "x"}
    async for server, _ in _serve(public_url=PUBLIC_URL, trust_proxy_headers=True):
        r = await server.post("/token", data=form, headers=remote)
        assert (r.status_code, r.json()["error"]) == (401, "invalid_client")
        await server.app.state.app_settings_store.save(AppSettings(allowed_ips=("10.0.0.0/8",)))
        r = await server.post("/token", data=form, headers=remote)
        assert (r.status_code, r.json()["code"]) == (403, "forbidden")
