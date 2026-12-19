# ruff: noqa: F811
"""A key ends itself: the phone's Sign out stops its key on the server too (UX-507)."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
OWN = "/api/v1/settings/api-keys/current"


def _alive(client: TestClient) -> set[str]:
    keys = asyncio.run(ak.list_keys(client.app.state.service.cache))
    return {k.label for k in keys if k.revoked_at is None}


@pytest.mark.parametrize(("scope", "kind"), [("write", "person"), ("read", "agent")])
def test_a_key_of_any_scope_and_kind_ends_itself_and_only_itself(
    client: TestClient, scope: str, kind: str
) -> None:
    cache = client.app.state.service.cache
    me = asyncio.run(ak.mint(cache, label="me", scope=scope, kind=kind))
    asyncio.run(ak.mint(cache, label="other", scope="write", kind="person"))
    auth = {**H, "Authorization": f"Bearer {me.token}"}
    assert client.delete(OWN, headers=auth).status_code == 204
    assert _alive(client) == {"other"}
    # The ended key is refused from then on.
    assert client.get("/api/v1/queries/find-items", headers=auth).status_code == 401


def test_a_key_fenced_to_a_project_may_end_itself(client: TestClient) -> None:
    cache = client.app.state.service.cache
    project = client.post("/api/v1/projects", json={"name": "Ops"}, headers=H).json()["id"]
    me = asyncio.run(
        ak.mint(cache, label="fenced", scope="write", kind="agent", projects=[(project, "read")])
    )
    auth = {**H, "Authorization": f"Bearer {me.token}"}
    assert client.delete(OWN, headers=auth).status_code == 204
    assert "fenced" not in _alive(client)


def test_a_call_without_a_key_ends_nothing(client: TestClient) -> None:
    cache = client.app.state.service.cache
    asyncio.run(ak.mint(cache, label="other", scope="write", kind="person"))
    r = client.delete(OWN, headers=H)
    assert r.status_code == 422 and r.json()["details"]["field"] == "key", r.json()
    assert _alive(client) == {"other"}
