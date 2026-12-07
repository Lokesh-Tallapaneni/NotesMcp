"""Syncing one backend needs an admin key, like every other way to start a sync."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
BACKENDS = ["github", "todoist", "azure", "notion", "dropbox"]


def _key(client: TestClient, scope: str) -> dict[str, str]:  # noqa: F811
    cache = client.app.state.service.cache
    minted = asyncio.run(ak.mint(cache, label=f"{scope}-key", scope=scope, kind="person"))
    return {**H, "Authorization": f"Bearer {minted.token}"}


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("scope", ["read", "write"])
def test_a_key_below_admin_cannot_start_a_backend_sync(
    client: TestClient,  # noqa: F811
    backend: str,
    scope: str,
) -> None:
    response = client.post(
        "/api/v1/sources/sync", json={"source": backend}, headers=_key(client, scope)
    )
    assert response.status_code == 403
    assert response.json()["code"] == "insufficient_scope"


@pytest.mark.parametrize("backend", BACKENDS)
def test_an_admin_key_gets_past_the_scope_check(client: TestClient, backend: str) -> None:  # noqa: F811
    response = client.post(
        "/api/v1/sources/sync", json={"source": backend}, headers=_key(client, "admin")
    )
    assert response.status_code != 403
