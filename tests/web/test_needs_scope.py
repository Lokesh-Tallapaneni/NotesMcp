# ruff: noqa: F811
"""Routes declare the key scope they need as a dependency, checked before the body is read."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from notesmcp.web.deps import needs_scope
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1"

ADMIN = [
    ("POST", f"{P}/sources/sync"),
    ("POST", f"{P}/sources/sync-all"),
    ("POST", f"{P}/sources/sync-all/wait"),
    ("POST", f"{P}/sources/sync-source"),
    ("GET", f"{P}/agents/thread"),
    ("POST", f"{P}/agents/rules"),
]
WRITE = [
    ("POST", f"{P}/saved-views"),
    ("DELETE", f"{P}/saved-views/none"),
    ("POST", f"{P}/items/none/pin"),
    ("POST", f"{P}/items/none/unpin"),
    ("POST", f"{P}/items/none/priority"),
    ("POST", f"{P}/projects/none/updates"),
    ("POST", f"{P}/projects/none/target"),
    ("POST", f"{P}/tags/create"),
    ("POST", f"{P}/inbox/changes/accept-all"),
    ("DELETE", f"{P}/attachments/none"),
]


def _call(client: TestClient, method: str, path: str, scope: str) -> int:
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label=f"{scope}-key", scope=scope, kind="person")
    ).token
    return client.request(
        method, path, headers={**H, "Authorization": f"Bearer {token}"}, json={}
    ).status_code


@pytest.mark.parametrize(("method", "path"), ADMIN)
@pytest.mark.parametrize("scope", ["read", "write"])
def test_admin_routes_refuse_lower_scopes(
    client: TestClient, method: str, path: str, scope: str
) -> None:
    assert _call(client, method, path, scope) == 403


@pytest.mark.parametrize(("method", "path"), WRITE)
def test_write_routes_refuse_a_read_key(client: TestClient, method: str, path: str) -> None:
    assert _call(client, method, path, "read") == 403


@pytest.mark.parametrize(("method", "path"), ADMIN)
def test_admin_key_gets_past_the_scope_check(client: TestClient, method: str, path: str) -> None:
    assert _call(client, method, path, "admin") != 403


@pytest.mark.parametrize(("method", "path"), WRITE)
@pytest.mark.parametrize("scope", ["write", "admin"])
def test_write_routes_accept_write_and_admin_keys(
    client: TestClient, method: str, path: str, scope: str
) -> None:
    assert _call(client, method, path, scope) != 403


def test_a_read_key_may_still_export(client: TestClient) -> None:
    assert _call(client, "GET", f"{P}/export", "read") == 200


def test_the_dependency_names_the_scope_it_needs() -> None:
    assert needs_scope("admin").dependency.__name__ == "needs_admin_scope"
