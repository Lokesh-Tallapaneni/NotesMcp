# ruff: noqa: F811
"""An agent-kind admin key may mint agent keys only; the owner's levers need a person admin key.

An agent's changes wait for the owner's review. A person key it minted itself would make its
changes count as the owner's, so minting person keys (directly or as a phone key), disconnecting a
source and signing every browser out are refused to agent keys of any scope.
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
