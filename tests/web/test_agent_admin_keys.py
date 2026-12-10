# ruff: noqa: F811
"""An agent-kind admin key may mint agent keys only; the owner's levers need a person admin key.

An agent's changes wait for the owner's review. A person key it minted itself, or a sign-in password
it chose, would make its changes count as the owner's, so minting person keys (directly or as a
phone key), setting the sign-in password, changing who may connect, revoking a person's key,
disconnecting a source and signing every browser out are refused to agent keys of any scope.
"""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1/settings"

OWNER_ONLY = [
    ("POST", f"{P}/api-keys", {"label": "escape", "scope": "admin", "kind": "person"}),
    ("POST", f"{P}/api-keys", {"label": "escape", "scope": "read", "kind": "person"}),
    ("POST", f"{P}/connect-phone", None),
    ("DELETE", f"{P}/sessions", None),
    ("DELETE", f"{P}/sources/local", None),
    # A webhook sends this server's changes to another site, so an agent could copy data out.
    ("GET", f"{P}/webhooks", None),
    ("POST", f"{P}/webhooks", {"url": "https://hooks.example.com/in", "events": ["item.created"]}),
    # With no password set yet, setting one asks for no secret; the agent could then sign in to
    # Settings as the owner, a person, and its changes would skip Review.
    (
        "PUT",
        f"{P}/sign-in-password",
        {"current": "", "new_password": "agent-chosen-pass", "confirm": "agent-chosen-pass"},
    ),
    (
        "PUT",
        f"{P}/security",
        {
            "allowed_origins": [],
            "allowed_ips": ["203.0.113.9"],
            "require_master_key_for_dashboard": False,
            "trust_proxy_headers": False,
        },
    ),
]


def _send(
    client: TestClient, method: str, path: str, body: object, *, kind: str
) -> tuple[int, dict[str, object]]:
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label=f"{kind}-admin", scope="admin", kind=kind)
    ).token
    r = client.request(method, path, headers={**H, "Authorization": f"Bearer {token}"}, json=body)
    return r.status_code, r.json() if r.content else {}


@pytest.mark.parametrize(("method", "path", "body"), OWNER_ONLY)
def test_an_agent_admin_key_is_refused_the_owners_levers(
    client: TestClient, method: str, path: str, body: object
) -> None:
    status, answer = _send(client, method, path, body, kind="agent")
    assert (status, answer.get("code")) == (403, "person_key_required"), answer


def test_an_agent_admin_key_mints_no_person_key_at_all(client: TestClient) -> None:
    _send(client, *OWNER_ONLY[0], kind="agent")
    keys = asyncio.run(ak.list_keys(client.app.state.service.cache))
    assert [k.label for k in keys if k.kind == "person"] == []


def test_an_agent_admin_key_may_still_mint_an_agent_key(client: TestClient) -> None:
    body = {"label": "helper", "scope": "write", "kind": "agent"}
    status, answer = _send(client, "POST", f"{P}/api-keys", body, kind="agent")
    assert status == 201 and answer["kind"] == "agent", answer


@pytest.mark.parametrize(("method", "path", "body"), OWNER_ONLY)
def test_a_person_admin_key_keeps_the_owners_levers(
    client: TestClient, method: str, path: str, body: object
) -> None:
    status, answer = _send(client, method, path, body, kind="person")
    assert status < 400 or answer.get("code") != "person_key_required", answer


def test_an_agent_admin_key_may_revoke_agent_keys_but_not_a_persons(client: TestClient) -> None:
    cache = client.app.state.service.cache
    phone = asyncio.run(ak.mint(cache, label="phone", scope="write", kind="person"))
    helper = asyncio.run(ak.mint(cache, label="helper", scope="write", kind="agent"))
    status, answer = _send(client, "DELETE", f"{P}/api-keys/{phone.prefix}", None, kind="agent")
    assert (status, answer.get("code")) == (403, "person_key_required"), answer
    status, _ = _send(client, "DELETE", f"{P}/api-keys/{helper.prefix}", None, kind="agent")
    assert status == 204
    alive = {k.label for k in asyncio.run(ak.list_keys(cache)) if k.revoked_at is None}
    assert "phone" in alive and "helper" not in alive
