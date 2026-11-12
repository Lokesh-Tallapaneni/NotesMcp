"""Every API route lives under /api/v1/<domain>; the old unversioned URLs are gone."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}

# (method, new path, old path) — one or more per domain, including every renamed endpoint family.
RENAMED = [
    ("post", "/api/v1/tags/list", "/api/list-tags"),
    ("post", "/api/v1/tags/create", "/api/create-tag"),
    ("post", "/api/v1/projects/list", "/api/list-projects"),
    ("get", "/api/v1/tasks/view", "/api/tasks-view"),
    ("get", "/api/v1/today/view", "/api/today-view"),
    ("get", "/api/v1/graph", "/api/graph-view"),
    ("get", "/api/v1/nav/counts", "/api/nav-counts"),
    ("get", "/api/v1/agents/connected-keys", "/api/connected-keys"),
    ("get", "/api/v1/agents/rules", "/api/agent-rules"),
    ("get", "/api/v1/pins", "/api/pinned"),
    ("get", "/api/v1/sources/sync-rules", "/api/sync-rules"),
    ("post", "/api/v1/sources/list", "/api/list-sources"),
    ("post", "/api/v1/queries/find-items", "/api/find-items"),
    ("post", "/api/v1/queries/search", "/api/search"),
    ("get", "/api/v1/activity/feed", "/api/activity-feed"),
    ("get", "/api/v1/dates/parse?text=tomorrow", "/api/parse-date?text=tomorrow"),
    ("get", "/api/v1/palette", "/api/cmdk"),
]
KEPT = [
    ("get", "/api/v1/health"),
    ("get", "/api/v1/export"),
    ("get", "/api/v1/priorities"),
    ("get", "/api/v1/saved-views"),
    ("get", "/api/v1/inbox/changes"),
    ("get", "/api/v1/sources"),
]


def _call(client: TestClient, method: str, path: str):  # noqa: F811
    kwargs = {"json": {}} if method == "post" else {}
    return getattr(client, method)(path, headers=H, **kwargs)


@pytest.mark.parametrize(("method", "new", "old"), RENAMED)
def test_a_renamed_endpoint_answers_at_its_domain_url_and_not_at_the_old_one(
    client: TestClient,  # noqa: F811
    method: str,
    new: str,
    old: str,
) -> None:
    # An empty probe body may be refused with 422; that still proves the handler was reached.
    assert _call(client, method, new).status_code in {200, 422}
    assert _call(client, method, old).status_code in {404, 405}


@pytest.mark.parametrize(("method", "path"), KEPT)
def test_an_unrenamed_endpoint_answers_under_v1_and_not_without_it(
    client: TestClient,  # noqa: F811
    method: str,
    path: str,
) -> None:
    assert _call(client, method, path).status_code == 200
    assert _call(client, method, path.replace("/api/v1/", "/api/")).status_code in {404, 405}


def test_a_static_items_route_is_not_swallowed_by_the_item_id_route(
    client: TestClient,  # noqa: F811
) -> None:
    made = client.post("/api/v1/items", json={"title": "T", "is_task": True}, headers=H).json()
    due = "2031-01-02T12:00:00+00:00"
    r = client.post("/api/v1/items/set-due", json={"item_id": made["id"], "due": due}, headers=H)
    assert r.status_code == 200 and r.json()["due_at"].startswith("2031-01-02")
    assert client.post("/api/v1/items/set-due", json={}, headers=H).status_code == 422


def test_the_two_sync_all_endpoints_are_distinct(client: TestClient) -> None:  # noqa: F811
    fire_and_forget = client.post("/api/v1/sources/sync-all", json={}, headers=H)
    waits = client.post("/api/v1/sources/sync-all/wait", json={}, headers=H)
    assert fire_and_forget.status_code == 202
    assert waits.status_code == 200 and "results" in waits.json()


def test_the_item_subresource_routers_share_the_items_prefix(
    client: TestClient,  # noqa: F811
) -> None:
    item = client.post("/api/v1/items", json={"title": "T"}, headers=H).json()["id"]
    assert client.post(f"/api/v1/items/{item}/pin", json={}, headers=H).json() == {"pinned": True}
    assert client.post(
        f"/api/v1/items/{item}/priority", json={"level": "high"}, headers=H
    ).json() == {"priority": "high"}
    assert client.get(f"/api/v1/items/{item}/links", headers=H).status_code == 200
    assert client.get(f"/api/v1/items/{item}/attachments", headers=H).status_code == 200
    assert client.get(f"/api/v1/items/{item}/view", headers=H).status_code == 200
    assert client.get(f"/api/v1/projects/{item}/view", headers=H).status_code in {200, 404}
