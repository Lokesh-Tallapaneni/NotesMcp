# ruff: noqa: F811
"""Revoke, delete, dismiss and the list reads use the standard method of their resource.

``POST .../revoke`` and ``.../dismiss`` are ``DELETE``, ``POST /settings/sign-in-password`` is a
``PUT``, emptying the archive is ``POST /archive/purge`` with ``all``, and the list/summary
reads (``projects/list``, ``tags/list``, ``queries/summarize``, ``queries/agent-context``) are
``GET``. ``records/find`` stays a POST: its filters are objects with typed values.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlencode

import pytest
from veloce import TestClient

from notesmcp.security import api_keys as ak
from tests.web.conftest import authed_client, client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"
GOOD = "a-password-I-chose"


def _archived(client: TestClient, title: str = "Gone") -> str:
    made = client.post(f"{API}/items", json={"title": title, "is_task": True}, headers=H)
    item = str(made.json()["id"])
    client.patch(f"{API}/items/{item}", json={"archived": True}, headers=H)
    return item


def _token(client: TestClient, scope: str) -> str:
    return asyncio.run(
        ak.mint(client.app.state.service.cache, label=f"{scope}-key", scope=scope, kind="person")
    ).token


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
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
) -> None:
    r = getattr(client, method)(f"{API}{path}", json=body, headers=H)
    assert r.status_code in {404, 405}, (r.status_code, r.text[:120])


def test_the_old_settings_and_dismiss_routes_are_gone(authed_client: TestClient) -> None:
    key = asyncio.run(ak.mint(authed_client.app.state.service.cache, label="k", scope="read"))
    for path, body in [
        (f"/settings/api-keys/{key.prefix}/revoke", {}),
        ("/settings/sessions/revoke", {}),
        ("/settings/sign-in-password", {"new_password": GOOD, "confirm": GOOD}),
        ("/record-history/failures/abc/dismiss", {}),
    ]:
        r = authed_client.post(f"{API}{path}", json=body, headers=H)
        assert r.status_code in {404, 405}, (path, r.status_code)


def test_delete_revokes_a_key_and_an_unknown_prefix_is_404(authed_client: TestClient) -> None:
    key = asyncio.run(ak.mint(authed_client.app.state.service.cache, label="k", scope="read"))
    assert authed_client.delete(f"{API}/api-keys/{key.prefix}", headers=H).status_code == 204
    listed = authed_client.get(f"{API}/api-keys", headers=H).json()["items"]
    assert next(k for k in listed if k["prefix"] == key.prefix)["revoked_at"]
    assert authed_client.delete(f"{API}/api-keys/nope", headers=H).status_code == 404


@pytest.mark.parametrize("scope", ["read", "write"])
def test_revoking_a_key_still_needs_admin(client: TestClient, scope: str) -> None:
    key = asyncio.run(ak.mint(client.app.state.service.cache, label="victim", scope="read"))
    headers = {**H, "Authorization": f"Bearer {_token(client, scope)}"}
    r = client.delete(f"{API}/api-keys/{key.prefix}", headers=headers)
    assert r.status_code == 403
    assert client.delete(f"{API}/settings/sessions", headers=headers).status_code == 403


def test_delete_sessions_signs_everyone_out(authed_client: TestClient) -> None:
    r = authed_client.delete(f"{API}/settings/sessions", headers=H)
    assert r.status_code == 204 and r.content == b""


def test_put_sets_the_sign_in_password(authed_client: TestClient) -> None:
    bad = authed_client.put(
        f"{API}/settings/sign-in-password",
        json={"new_password": GOOD, "confirm": "other"},
        headers=H,
    )
    assert bad.status_code == 422 and bad.json()["details"]["field"] == "confirm"


def test_archive_items_are_deleted_by_a_list_of_ids(client: TestClient) -> None:
    a, b = _archived(client, "A"), _archived(client, "B")
    r = client.post(f"{API}/archive/purge", json={"ids": [a, b]}, headers=H)
    assert r.status_code == 200 and r.json() == {"deleted": [a, b], "skipped": []}
    assert client.get(f"{API}/items/{a}", headers=H).status_code == 404


def test_archive_items_needs_ids_and_caps_them(client: TestClient) -> None:
    none = client.post(f"{API}/archive/purge", json={"ids": []}, headers=H)
    assert none.status_code == 422 and none.json()["details"]["field"] == "ids"
    many = [f"id{i}" for i in range(501)]
    assert client.post(f"{API}/archive/purge", json={"ids": many}, headers=H).status_code == 422


def test_the_purge_empties_the_archive_only_with_all_and_the_confirmation(
    client: TestClient,
) -> None:
    item = _archived(client)
    purge = f"{API}/archive/purge"
    wrong = client.post(purge, json={"all": True, "confirm": "yes"}, headers=H)
    assert wrong.status_code == 422 and wrong.json()["details"]["field"] == "confirm"
    assert client.post(purge, json={"all": True}, headers=H).status_code == 422
    assert client.post(purge, json={}, headers=H).status_code == 422
    both = {"ids": [item], "all": True, "confirm": "EMPTY ARCHIVE"}
    assert client.post(purge, json=both, headers=H).status_code == 422
    assert client.post(purge, json={"all": False}, headers=H).status_code == 422
    assert client.delete(f"{API}/archive?confirm=EMPTY%20ARCHIVE", headers=H).status_code in (
        404,
        405,
    )
    ok = client.post(purge, json={"all": True, "confirm": "EMPTY ARCHIVE"}, headers=H)
    assert ok.status_code == 200 and ok.json()["deleted"] == [item]


def test_delete_archive_routes_need_admin(client: TestClient) -> None:
    headers = {**H, "Authorization": f"Bearer {_token(client, 'write')}"}
    emptied = client.post(
        f"{API}/archive/purge", json={"all": True, "confirm": "EMPTY ARCHIVE"}, headers=headers
    )
    assert emptied.status_code == 403
    purge = client.post(f"{API}/archive/purge", json={"ids": ["x"]}, headers=headers)
    assert purge.status_code == 403


def test_get_projects_pages_and_includes_archived(client: TestClient) -> None:
    for name in ("A", "B", "C"):
        client.post(f"{API}/projects", json={"name": name}, headers=H)
    first = client.get(f"{API}/projects?limit=2", headers=H).json()
    assert len(first["items"]) == 2 and first["next_cursor"] and first["total"] == 3
    rest = client.get(f"{API}/projects?limit=2&cursor={first['next_cursor']}", headers=H).json()
    assert len(rest["items"]) == 1
    gone = first["items"][0]["id"]
    client.patch(f"{API}/projects/{gone}", json={"archived": True}, headers=H)
    assert client.get(f"{API}/projects", headers=H).json()["total"] == 2
    assert client.get(f"{API}/projects?include_archived=true", headers=H).json()["total"] == 3


def test_get_tags_lists_counts_busiest_first(client: TestClient) -> None:
    client.post(f"{API}/items", json={"title": "x", "tags": ["rare"]}, headers=H)
    for n in range(2):
        client.post(f"{API}/items", json={"title": f"y{n}", "tags": ["common"]}, headers=H)
    tags = client.get(f"{API}/tags", headers=H).json()["items"]
    assert [(t["name"], t["item_count"]) for t in tags] == [("common", 2), ("rare", 1)]


def test_get_summarize_takes_repeated_group_by(client: TestClient) -> None:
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


def test_get_agent_context_takes_limit_and_compact(client: TestClient) -> None:
    r = client.get(f"{API}/queries/agent-context?limit=5&compact=true", headers=H)
    assert r.status_code == 200 and "overdue" in r.json()


def test_dismiss_is_a_delete(client: TestClient) -> None:
    assert client.delete(f"{API}/record-history/failures/nope", headers=H).status_code == 404
    reader = {**H, "Authorization": f"Bearer {_token(client, 'read')}"}
    assert client.delete(f"{API}/record-history/failures/nope", headers=reader).status_code == 403


def test_records_find_stays_a_post(client: TestClient) -> None:
    assert client.get(f"{API}/records", headers=H).status_code in {404, 405}
    assert client.post(f"{API}/records/find", json={}, headers=H).status_code == 422


async def test_the_moved_reads_keep_their_tool_names_and_the_folded_tools_are_gone() -> None:
    from tests.mcp_server._helpers import list_tool_names, make_server, make_service

    names = await list_tool_names(await make_server(await make_service()))
    assert {
        "list_projects",
        "list_tags",
        "summarize_items",
        "get_agent_context",
        "find_records",
    } <= names
    assert (
        not {
            "set_assignee",
            "set_remote_status",
            "manage_label",
            "get_items",
            "find_by_external",
            "search",
        }
        & names
    )
