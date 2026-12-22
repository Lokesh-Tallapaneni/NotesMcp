"""Every API route lives under /api/v1/<domain>; the old unversioned URLs are gone."""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp import __version__
from notesmcp.core.paths import API_REVISION
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}

# (method, new path, old path) — one or more per domain, including every renamed endpoint family.
RENAMED = [
    ("get", "/api/v1/tags", "/api/list-tags"),
    ("get", "/api/v1/projects", "/api/list-projects"),
    ("get", "/api/ui/tasks/view", "/api/tasks-view"),
    ("get", "/api/ui/today/view", "/api/today-view"),
    ("get", "/api/ui/graph", "/api/graph-view"),
    ("get", "/api/ui/nav/counts", "/api/nav-counts"),
    ("get", "/api/v1/api-keys/connected", "/api/connected-keys"),
    ("get", "/api/v1/agent-rules", "/api/agent-rules"),
    ("get", "/api/v1/sources/sync-rules", "/api/sync-rules"),
    ("get", "/api/v1/queries/find-items", "/api/find-items"),
    ("get", "/api/v1/queries/search?q=x", "/api/search"),
    ("get", "/api/v1/changes", "/api/activity-feed"),
    ("get", "/api/ui/dates/parse?text=tomorrow", "/api/parse-date?text=tomorrow"),
    ("get", "/api/ui/palette", "/api/cmdk"),
]
KEPT = [
    ("get", "/api/v1/health"),
    ("get", "/api/v1/export"),
    ("get", "/api/v1/saved-views?scope=tasks"),
    ("get", "/api/v1/changes?review=pending"),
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
    r = client.post(
        "/api/v1/items/bulk", json={"action": "complete", "ids": [made["id"]]}, headers=H
    )
    assert r.status_code == 200, r.text
    assert client.post("/api/v1/items/bulk", json={}, headers=H).status_code == 422


def test_the_item_subresource_routers_share_the_items_prefix(
    client: TestClient,  # noqa: F811
) -> None:
    item = client.post("/api/v1/items", json={"title": "T"}, headers=H).json()["id"]
    edited = client.patch(f"/api/v1/items/{item}", json={"pinned": True}, headers=H)
    assert edited.json()["pinned"] is True
    assert client.get(f"/api/v1/items/{item}/links", headers=H).status_code == 200
    assert client.get(f"/api/v1/items/{item}/attachments", headers=H).status_code == 200
    assert client.get(f"/api/ui/items/{item}/view", headers=H).status_code == 200
    assert client.get(f"/api/ui/projects/{item}/view", headers=H).status_code in {200, 404}


def test_liveness_names_the_api_revision_and_the_server_version(
    client: TestClient,  # noqa: F811
) -> None:
    body = client.get("/healthz").json()
    assert body["api_revision"] == API_REVISION and body["server_version"] == __version__


@pytest.mark.parametrize("path", ["/api/v1/health", "/api/ui/today/view", "/api/v1/nope", "/"])
def test_every_answer_carries_the_api_revision_header(
    client: TestClient,  # noqa: F811
    path: str,
) -> None:
    assert client.get(path, headers=H).headers["X-NotesMCP-API-Revision"] == str(API_REVISION)


@pytest.mark.parametrize(
    "page_helper", ["/graph", "/tasks/by-project", "/dates/parse?text=x", "/record-search?q=x"]
)
def test_a_page_helper_answers_under_the_ui_prefix_only(
    client: TestClient,  # noqa: F811
    page_helper: str,
) -> None:
    assert _call(client, "get", "/api/ui" + page_helper).status_code == 200
    assert _call(client, "get", "/api/v1" + page_helper).status_code == 404
