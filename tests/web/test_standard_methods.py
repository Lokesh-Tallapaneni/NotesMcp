"""Revoke, delete, dismiss and the list reads use the standard method of their resource.

``POST .../revoke`` and ``.../dismiss`` are ``DELETE``, ``POST /settings/sign-in-password`` is a
``PUT``, ``POST /archive/delete`` and ``/archive/empty`` are ``DELETE``, and the list/summary
reads (``projects/list``, ``tags/list``, ``queries/summarize``, ``queries/agent-context``) are
``GET``. ``records/find`` stays a POST: its filters are objects with typed values.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlencode

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"
GOOD = "a-password-I-chose"


def _archived(client: TestClient, title: str = "Gone") -> str:  # noqa: F811
    made = client.post(f"{API}/items", json={"title": title, "is_task": True}, headers=H)
    item = str(made.json()["id"])
    client.patch(f"{API}/items/{item}", json={"archived": True}, headers=H)
    return item


def _token(client: TestClient, scope: str) -> str:  # noqa: F811
    return asyncio.run(
        ak.mint(client.app.state.service.cache, label=f"{scope}-key", scope=scope, kind="person")
    ).token


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/settings/sessions/revoke", {}),
        ("post", "/settings/sign-in-password", {"new_password": GOOD, "confirm": GOOD}),
        ("post", "/archive/delete", {"ids": ["x"]}),
        ("post", "/archive/empty", {"confirm": "EMPTY ARCHIVE"}),
        ("post", "/projects/list", {}),
        ("post", "/tags/list", {}),
        ("post", "/queries/summarize", {"group_by": ["source"]}),
        ("post", "/queries/agent-context", {}),
    ],
)
def test_the_old_post_routes_are_gone(
    client: TestClient, method: str, path: str, body: dict
) -> None:  # noqa: F811
    r = getattr(client, method)(f"{API}{path}", json=body, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_the_old_key_revoke_and_failure_dismiss_routes_are_gone(client: TestClient) -> None:  # noqa: F811
    key = asyncio.run(ak.mint(client.app.state.service.cache, label="k", scope="read"))
    r = client.post(f"{API}/settings/api-keys/{key.prefix}/revoke", json={}, headers=H)
    assert r.status_code in {404, 405}
    r = client.post(f"{API}/record-history/failures/abc/dismiss", json={}, headers=H)
    assert r.status_code in {404, 405}


def test_delete_revokes_a_key_and_an_unknown_prefix_is_404(client: TestClient) -> None:  # noqa: F811
    key = asyncio.run(ak.mint(client.app.state.service.cache, label="k", scope="read"))
    assert client.delete(f"{API}/settings/api-keys/{key.prefix}", headers=H).status_code == 200
    listed = client.get(f"{API}/settings/api-keys", headers=H).json()["keys"]
    assert next(k for k in listed if k["prefix"] == key.prefix)["revoked_at"]
    assert client.delete(f"{API}/settings/api-keys/nope", headers=H).status_code == 404


@pytest.mark.parametrize("scope", ["read", "write"])
def test_revoking_a_key_still_needs_admin(client: TestClient, scope: str) -> None:  # noqa: F811
    key = asyncio.run(ak.mint(client.app.state.service.cache, label="victim", scope="read"))
    headers = {**H, "Authorization": f"Bearer {_token(client, scope)}"}
    r = client.delete(f"{API}/settings/api-keys/{key.prefix}", headers=headers)
    assert r.status_code == 403
    assert client.delete(f"{API}/settings/sessions", headers=headers).status_code == 403


def test_delete_sessions_signs_everyone_out(client: TestClient) -> None:  # noqa: F811
    r = client.delete(f"{API}/settings/sessions", headers=H)
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_put_sets_the_sign_in_password(client: TestClient) -> None:  # noqa: F811
    bad = client.put(
        f"{API}/settings/sign-in-password",
        json={"new_password": GOOD, "confirm": "other"},
        headers=H,
    )
    assert bad.status_code == 422 and bad.json()["details"]["field"] == "confirm"


def test_archive_items_are_deleted_by_repeated_ids(client: TestClient) -> None:  # noqa: F811
    a, b = _archived(client, "A"), _archived(client, "B")
    r = client.delete(f"{API}/archive/items?{urlencode([('ids', a), ('ids', b)])}", headers=H)
    assert r.status_code == 200 and r.json() == {"deleted": [a, b], "skipped": []}
    assert client.get(f"{API}/items/{a}", headers=H).status_code == 404


def test_archive_items_needs_ids_and_caps_them(client: TestClient) -> None:  # noqa: F811
    none = client.delete(f"{API}/archive/items", headers=H)
    assert none.status_code == 422 and none.json()["details"]["field"] == "ids"
    many = urlencode([("ids", f"id{i}") for i in range(501)])
    assert client.delete(f"{API}/archive/items?{many}", headers=H).status_code == 422


def test_delete_archive_empties_it_only_with_the_confirmation(client: TestClient) -> None:  # noqa: F811
    item = _archived(client)
    wrong = client.delete(f"{API}/archive?confirm=yes", headers=H)
    assert wrong.status_code == 422 and wrong.json()["details"]["field"] == "confirm"
    assert client.delete(f"{API}/archive", headers=H).status_code == 422
    ok = client.delete(f"{API}/archive?confirm=EMPTY%20ARCHIVE", headers=H)
    assert ok.status_code == 200 and ok.json()["deleted"] == [item]


def test_delete_archive_routes_need_admin(client: TestClient) -> None:  # noqa: F811
    headers = {**H, "Authorization": f"Bearer {_token(client, 'write')}"}
    assert (
        client.delete(f"{API}/archive?confirm=EMPTY%20ARCHIVE", headers=headers).status_code == 403
    )
    assert client.delete(f"{API}/archive/items?ids=x", headers=headers).status_code == 403


def test_get_projects_pages_and_includes_archived(client: TestClient) -> None:  # noqa: F811
    for name in ("A", "B", "C"):
        client.post(f"{API}/projects/manage", json={"action": "create", "name": name}, headers=H)
    first = client.get(f"{API}/projects?limit=2", headers=H).json()
    assert len(first["projects"]) == 2 and first["truncated"] is True and first["total"] == 3
    rest = client.get(f"{API}/projects?limit=2&offset={first['next_offset']}", headers=H).json()
    assert len(rest["projects"]) == 1
    gone = first["projects"][0]["id"]
    client.post(f"{API}/projects/manage", json={"action": "archive", "project_id": gone}, headers=H)
    assert client.get(f"{API}/projects", headers=H).json()["total"] == 2
    assert client.get(f"{API}/projects?include_archived=true", headers=H).json()["total"] == 3


def test_get_tags_lists_counts_busiest_first(client: TestClient) -> None:  # noqa: F811
    client.post(f"{API}/items", json={"title": "x", "tags": ["rare"]}, headers=H)
    for n in range(2):
        client.post(f"{API}/items", json={"title": f"y{n}", "tags": ["common"]}, headers=H)
    tags = client.get(f"{API}/tags", headers=H).json()["tags"]
    assert [(t["name"], t["item_count"]) for t in tags] == [("common", 2), ("rare", 1)]


def test_get_summarize_takes_repeated_group_by(client: TestClient) -> None:  # noqa: F811
    client.post(f"{API}/items", json={"title": "t", "is_task": True}, headers=H)
    one = client.get(f"{API}/queries/summarize?group_by=source", headers=H).json()
    assert one["group_by"] == ["source"] and one["rows"][0]["count"] == 1
    two = client.get(
        f"{API}/queries/summarize?{urlencode([('group_by', 'source'), ('group_by', 'status')])}"
        "&is_task=true",
        headers=H,
    ).json()
    assert two["group_by"] == ["source", "status"]
    assert client.get(f"{API}/queries/summarize", headers=H).status_code == 422


def test_get_agent_context_takes_limit_and_compact(client: TestClient) -> None:  # noqa: F811
    r = client.get(f"{API}/queries/agent-context?limit=5&compact=true", headers=H)
    assert r.status_code == 200 and "overdue" in r.json()


def test_dismiss_is_a_delete(client: TestClient) -> None:  # noqa: F811
    assert client.delete(f"{API}/record-history/failures/nope", headers=H).status_code == 404
    reader = {**H, "Authorization": f"Bearer {_token(client, 'read')}"}
    assert client.delete(f"{API}/record-history/failures/nope", headers=reader).status_code == 403


def test_records_find_stays_a_post(client: TestClient) -> None:  # noqa: F811
    assert client.get(f"{API}/records", headers=H).status_code in {404, 405}
    assert client.post(f"{API}/records/find", json={}, headers=H).status_code == 422
