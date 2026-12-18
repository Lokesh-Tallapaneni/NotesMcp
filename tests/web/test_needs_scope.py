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
    ("GET", f"{P}/messages"),
    ("PATCH", f"{P}/agent-rules/hold_deletes"),
]
WRITE = [
    ("POST", f"{P}/saved-views"),
    ("DELETE", f"{P}/saved-views/none"),
    ("PATCH", f"{P}/items/none"),
    ("POST", f"{P}/projects/none/updates"),
    ("POST", f"{P}/changes/accept-all"),
    ("DELETE", f"{P}/attachments/none"),
]


def _send(client: TestClient, method: str, path: str, scope: str, body: object) -> tuple[int, str]:
    token = asyncio.run(
        ak.mint(client.app.state.service.cache, label=f"{scope}-key", scope=scope, kind="person")
    ).token
    r = client.request(method, path, headers={**H, "Authorization": f"Bearer {token}"}, json=body)
    return r.status_code, str(r.json().get("code", "")) if r.content else ""


def _call(client: TestClient, method: str, path: str, scope: str) -> int:
    return _send(client, method, path, scope, {})[0]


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


MALFORMED = [
    ("POST", f"{P}/items", {"title": 123}),
    ("POST", f"{P}/items", {"title": "x", "bogus_field": 1}),
    ("POST", f"{P}/tags", {"name": "x", "bogus_field": 1}),
    ("POST", f"{P}/projects", {"name": "x", "bogus_field": 1}),
    ("POST", f"{P}/messages/broadcast", {"body": "x", "bogus_field": 1}),
    ("PATCH", f"{P}/items/none", {"title": 5}),
]


@pytest.mark.parametrize(("method", "path", "body"), MALFORMED)
def test_a_read_key_is_refused_before_its_arguments_are_checked(
    client: TestClient, method: str, path: str, body: object
) -> None:
    # Checking the arguments first would tell a key without permission what the route accepts.
    assert _send(client, method, path, "read", body) == (403, "insufficient_scope")


@pytest.mark.parametrize(("method", "path", "body"), MALFORMED)
def test_a_write_key_still_hears_what_is_wrong_with_its_arguments(
    client: TestClient, method: str, path: str, body: object
) -> None:
    status, code = _send(client, method, path, "write", body)
    assert 400 <= status < 500 and status != 403 and code != "insufficient_scope"


def test_a_read_key_editing_a_project_is_refused_before_its_arguments(
    client: TestClient,
) -> None:
    assert _send(client, "PATCH", f"{P}/projects/none", "read", {"name": 5}) == (
        403,
        "insufficient_scope",
    )
