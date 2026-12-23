"""v3 shell, Today and Tasks pages and the JSON endpoints behind them."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import client, tag_id  # noqa: F401
from tests.web.test_shell_declutter import _service


def _make(client: TestClient, title: str, **body: object) -> str:  # noqa: F811
    due = body.pop("due", None)
    r = client.post("/api/v1/items", json={"title": title, "is_task": True, **body})
    assert r.status_code == 201, r.text
    item_id = str(r.json()["id"])
    if due is not None:
        assert client.patch(f"/api/v1/items/{item_id}", json={"due": due}).status_code == 200
    return item_id


# --- pages ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("path", "marker"), [("/today", "Today"), ("/tasks", "Tasks")])
def test_pages_render_the_shell_with_assets_and_no_inline_data(client, path, marker) -> None:  # noqa: F811
    _make(client, "SECRET-TITLE-NOT-IN-HTML")
    r = client.get(path)
    assert r.status_code == 200
    html = r.text
    assert 'class="side"' in html and marker in html
    assert "/static/ds.css?v=" in html
    # data is fetched from the API, never rendered into the page
    assert "SECRET-TITLE-NOT-IN-HTML" not in html


def test_root_redirects_to_today(client) -> None:  # noqa: F811
    r = client.get("/", follow_redirects=False, headers={"Cookie": "nm_setup_later=1"})
    assert r.status_code == 307 and r.headers["location"] == "/today"


# --- /api/ui/tasks/view ------------------------------------------------------------------------


def test_tasks_view_classifies_overdue_waiting_and_open(client) -> None:  # noqa: F811
    past = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    blocker = _make(client, "Blocker", due=past)
    blocked = _make(client, "Blocked")
    _make(client, "Plain", tags=["errand"])
    client.post(
        "/api/v1/links",
        json={"from_item_id": blocker, "to_item_id": blocked, "link_type": "blocks"},
    )

    data = client.get("/api/ui/tasks/view").json()
    by_title = {t["title"]: t for t in data["items"]}
    assert by_title["Blocker"]["status"] == "overdue"
    assert by_title["Blocker"]["days_overdue"] == 3
    assert by_title["Blocker"]["holds_up"] == 1
    assert by_title["Blocked"]["status"] == "waiting"
    assert by_title["Blocked"]["waiting_on"] == 1
    assert by_title["Plain"]["status"] == "open" and by_title["Plain"]["tag_names"] == ["errand"]
    # tab_counts count every row, not only the page (counts was dropped for that, PERF-305).
    assert data["tab_counts"]["all"] == 3 and data["tab_counts"]["overdue"] == 1
    assert data["tab_counts"]["waiting"] == 1 and data["tab_counts"]["nodue"] == 2


def test_tasks_view_excludes_done_and_archived_and_notes(client) -> None:  # noqa: F811
    done = _make(client, "Finished")
    client.patch(f"/api/v1/items/{done}", json={"done": True})
    gone = _make(client, "Archived")
    client.patch(f"/api/v1/items/{gone}", json={"archived": True})
    client.post("/api/v1/items", json={"title": "A note", "is_task": False})
    data = client.get("/api/ui/tasks/view").json()
    assert data["items"] == []
    assert data["done_total"] == 1


def test_tasks_view_is_empty_for_a_fresh_workspace(client) -> None:  # noqa: F811
    data = client.get("/api/ui/tasks/view").json()
    assert data["items"] == [] and data["next_cursor"] is None
    assert data["tab_counts"] == dict.fromkeys(("all", "overdue", "today", "waiting", "nodue"), 0)


# --- /api/ui/today/view ------------------------------------------------------------------------


def test_today_view_buckets(client) -> None:  # noqa: F811
    now = datetime.now(UTC)
    _make(client, "Late", due=(now - timedelta(days=2)).isoformat())
    _make(client, "Soon", due=(now + timedelta(days=3)).isoformat())
    _make(client, "Undated")
    data = client.get("/api/ui/today/view").json()
    assert [t["title"] for t in data["act_now"]] == ["Late"]
    assert [t["title"] for t in data["rest_of_week"]] == ["Soon"]
    assert data["week"]["overdue"] == 1 and data["week"]["open"] == 3
    assert sum(data["created_per_day"].values()) == 3
    assert {r["project"] for r in data["by_project"]} == {"No project"}


def test_today_view_reports_the_longest_waiting_chain(client) -> None:  # noqa: F811
    a, b, c = _make(client, "A"), _make(client, "B"), _make(client, "C")
    client.post("/api/v1/links", json={"from_item_id": a, "to_item_id": b, "link_type": "blocks"})
    client.post("/api/v1/links", json={"from_item_id": b, "to_item_id": c, "link_type": "blocks"})
    chain = client.get("/api/ui/today/view").json()["holding_up"]
    assert [n["title"] for n in chain] == ["A", "B", "C"]


def test_each_task_in_the_waiting_chain_carries_its_ref(client) -> None:  # noqa: F811
    """Undated chain tasks are in no other Today list; the chain row is where their id shows."""
    a, b = _make(client, "A"), _make(client, "B")
    client.post("/api/v1/links", json={"from_item_id": a, "to_item_id": b, "link_type": "blocks"})
    refs = {i: client.get(f"/api/v1/items/{i}").json()["item"]["ref"] for i in (a, b)}
    chain = client.get("/api/ui/today/view").json()["holding_up"]
    assert [(n["id"], n["ref"]) for n in chain] == [(a, refs[a]), (b, refs[b])]
    assert all(r and r.startswith("#") for r in refs.values())


# --- /api/ui/nav/counts ------------------------------------------------------------------------


def test_nav_counts_match_the_data(client) -> None:  # noqa: F811
    _make(client, "t1")
    _make(client, "t2")
    client.post("/api/v1/items", json={"title": "n1", "is_task": False})
    data = client.get("/api/ui/nav/counts").json()
    assert (data["tasks"], data["notes"]) == (2, 1)
    assert data["sources"][0]["name"] == "local"
    assert data["sources_attention"] == 0


def test_a_provider_never_connected_does_not_need_attention() -> None:
    # Every provider is registered so Settings can connect it; one never set up is not a problem.
    svc = asyncio.run(_service(["local", "github", "todoist"]))
    data = TestClient(create_app(service=svc)).get("/api/ui/nav/counts").json()
    assert data["sources_attention"] == 0


# --- Notes, Upcoming, Archive, Insights ------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "heading"),
    [
        ("/notes", "Notes"),
        ("/upcoming", "Upcoming"),
        ("/archive", "Archive"),
        ("/insights", "Insights"),
    ],
)
def test_list_pages_render_the_shell(client, path, heading) -> None:  # noqa: F811
    r = client.get(path)
    assert r.status_code == 200
    assert f'<h1 class="page-title">{heading}</h1>' in r.text
    assert 'aria-current="page"' in r.text


def test_upcoming_query_returns_only_dated_open_tasks_in_order(client) -> None:  # noqa: F811
    now = datetime.now(UTC)
    _make(client, "Later", due=(now + timedelta(days=5)).isoformat())
    _make(client, "Sooner", due=(now + timedelta(days=1)).isoformat())
    _make(client, "No date")
    done = _make(client, "Done", due=(now + timedelta(days=2)).isoformat())
    client.patch(f"/api/v1/items/{done}", json={"done": True})
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
    r = client.get(
        "/api/v1/queries/find-items",
        params={
            "is_task": "true",
            "done": "false",
            "has_due": "true",
            "due_after": start,
            "order_by": "due",
            "order": "asc",
        },
    )
    assert [i["title"] for i in r.json()["items"]] == ["Sooner", "Later"]


def test_archive_and_restore_round_trip_through_the_api(client) -> None:  # noqa: F811
    item = _make(client, "Shelved")
    client.patch(f"/api/v1/items/{item}", json={"archived": True})
    archived = client.get("/api/v1/queries/find-items?include_archived=true").json()["items"]
    assert [i["title"] for i in archived if i["archived"]] == ["Shelved"]
    assert client.get("/api/v1/queries/find-items").json()["items"] == []
    assert client.patch(f"/api/v1/items/{item}", json={"archived": False}).status_code == 200
    assert [i["title"] for i in client.get("/api/v1/queries/find-items").json()["items"]] == [
        "Shelved"
    ]


def test_restore_of_an_unknown_item_is_404(client) -> None:  # noqa: F811
    # An item is restored by un-archiving it; the 404 must be the item's, not a missing route's.
    r = client.patch("/api/v1/items/01NOSUCHITEM000000000000", json={"archived": False})
    assert r.status_code == 404 and r.json()["code"] == "not_found"


# --- Projects, Tags, Activity, Sources -------------------------------------------------------


@pytest.mark.parametrize("path", ["/projects", "/tags", "/activity", "/sources"])
def test_management_pages_render_the_shell(client, path) -> None:  # noqa: F811
    r = client.get(path)
    assert r.status_code == 200
    assert 'class="side"' in r.text and "/static/admin.js?v=" in r.text


def test_project_create_rename_archive_cycle_via_api(client) -> None:  # noqa: F811
    created = client.post("/api/v1/projects", json={"name": "Alpha"}).json()
    client.patch(f"/api/v1/projects/{created['id']}", json={"name": "Beta"})
    names = [p["name"] for p in client.get("/api/v1/projects").json()["items"]]
    assert names == ["Beta"]
    client.patch(f"/api/v1/projects/{created['id']}", json={"archived": True})
    assert client.get("/api/v1/projects").json()["items"] == []
    everything = client.get("/api/v1/projects?include_archived=true").json()
    assert everything["items"][0]["archived"] is True


def test_project_create_rejects_an_empty_name(client) -> None:  # noqa: F811
    r = client.post("/api/v1/projects", json={"name": "   "})
    assert r.status_code in (400, 422)


def test_tag_manage_cycle_and_refusals_via_api(client) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "a", "tags": ["one", "two"]})
    uno = tag_id(client, "one")
    ok = client.patch(f"/api/v1/tags/{uno}", json={"name": "uno"})
    assert ok.status_code == 200
    # A name another tag has merges into it, so uno is gone.
    merged = client.patch(f"/api/v1/tags/{uno}", json={"name": "two"})
    assert merged.status_code == 200 and merged.json()["id"] == tag_id(client, "two")
    missing = client.delete("/api/v1/tags/01NOSUCHTAG0000000000000000")
    assert missing.status_code == 404
    assert client.delete(f"/api/v1/tags/{uno}").status_code == 404
    names = {t["name"] for t in client.get("/api/v1/tags").json()["items"]}
    assert names == {"two"}


def test_the_change_log_pages_and_reports_truncation(client) -> None:  # noqa: F811
    for n in range(7):
        client.post("/api/v1/items", json={"title": f"item {n}"})
    first = client.get("/api/v1/changes?limit=5").json()
    assert len(first["items"]) == 5 and first["next_cursor"] is not None
    rest = client.get("/api/v1/changes", params={"limit": 5, "cursor": first["next_cursor"]}).json()
    assert len(rest["items"]) == 2 and rest["next_cursor"] is None


# --- Search, Inbox, Agents -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "heading"), [("/search", "Search"), ("/inbox", "Inbox"), ("/agents", "Agents")]
)
def test_search_inbox_agents_render_the_shell(client, path, heading) -> None:  # noqa: F811
    r = client.get(path)
    assert r.status_code == 200
    script = {"Search": "search", "Inbox": "inbox", "Agents": "agents"}[heading]
    assert (
        f'<h1 class="page-title">{heading}</h1>' in r.text and f"/static/{script}.js?v=" in r.text
    )


def test_search_api_finds_items_with_marked_snippets_and_empty_query_is_handled(client) -> None:  # noqa: F811
    client.post("/api/v1/items", json={"title": "Quarterly roadmap", "body": "plan the roadmap"})
    hits = client.get("/api/v1/queries/search?q=roadmap&limit=10").json()["items"]
    assert hits and "[roadmap]" in hits[0]["snippet"].lower()
    miss = client.get("/api/v1/queries/search?q=zzzzqqq&limit=10").json()
    assert miss["items"] == []


def test_connected_keys_reports_never_used_keys(client) -> None:  # noqa: F811
    import asyncio

    from notesmcp.security import api_keys as ak

    asyncio.run(ak.mint(client.app.state.service.cache, label="idle", scope="read"))
    keys = client.get("/api/v1/api-keys/connected").json()["items"]
    assert [(k["label"], k["scope"], k["last_used_at"]) for k in keys] == [("idle", "read", None)]


def test_welcome_page_renders_and_tracks_progress_inputs(client) -> None:  # noqa: F811
    r = client.get("/welcome")
    assert r.status_code == 200 and '<h1 class="page-title">Welcome</h1>' in r.text
    before = client.get("/api/ui/nav/counts").json()
    assert before["tasks"] + before["notes"] == 0
    client.post("/api/v1/items", json={"title": "first note"})
    after = client.get("/api/ui/nav/counts").json()
    assert after["tasks"] + after["notes"] == 1


def test_settings_page_accepts_a_tab_parameter(authed_client) -> None:
    r = authed_client.get("/settings?tab=keys")
    assert r.status_code == 200 and "/static/settings.js?v=" in r.text
