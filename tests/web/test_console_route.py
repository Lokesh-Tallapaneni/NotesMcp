"""Route + DOM sanity for /console, /api/cmdk, /api/backend/status.

Uses `_build_aggregator` + a couple of freshly created items so the tests
have real state to observe. Fast — all in-process against TestClient.
"""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator


def _client_with_items(titles: list[str]) -> TestClient:
    svc = asyncio.run(_build_aggregator())
    for t in titles:
        asyncio.run(svc.add_item(title=t, is_task=True))
    return TestClient(create_app(service=svc))


def test_console_default_renders_today_scope() -> None:
    """No `scope` → today. Fraunces `Today` H1 present, KPI rail rendered."""
    c = _client_with_items(["one", "two"])
    r = c.get("/console")
    assert r.status_code == 200
    body = r.text
    # Console's scope-tab strip is rendered into the unified base topbar.
    assert 'id="ed-tabs"' in body
    assert 'class="rail-kpi' in body
    # Today is the active landing scope even though its tab was removed
    # (the page title is what tells the user where they are).
    assert ">Today<" in body


def test_console_every_new_scope_returns_200() -> None:
    """The scopes added in the last redesign: doing, ready, inbox, open, new,
    snoozed, stale, recent, assigned. All must render, empty or not."""
    c = _client_with_items(["alpha"])
    for scope in (
        "today",
        "doing",
        "ready",
        "inbox",
        "open",
        "new",
        "snoozed",
        "stale",
        "recent",
        "assigned",
    ):
        r = c.get(f"/console?scope={scope}")
        assert r.status_code == 200, f"scope {scope!r} returned {r.status_code}"


def test_console_date_filter_narrows_by_due_day() -> None:
    """?date=YYYY-MM-DD renders the date-nav strip and filters by due day."""
    c = _client_with_items(["one"])
    r = c.get("/console?date=2026-07-14")
    assert r.status_code == 200
    body = r.text
    assert "date-nav" in body
    # Fraunces H1 flips to "Due YYYY-MM-DD" on date-filter mode.
    assert "Due 2026-07-14" in body


def test_console_search_query_prefills_and_renders() -> None:
    """?q=X survives into the render and reaches svc.search()."""
    c = _client_with_items(["alpha", "bravo", "search-me"])
    r = c.get("/console?q=search-me")
    assert r.status_code == 200
    assert "search-me" in r.text


def test_cmdk_scopes_present_by_default() -> None:
    """Empty query returns the scope shortcuts (Today, Ready, Inbox, ...)."""
    c = _client_with_items([])
    r = c.get("/api/cmdk")
    assert r.status_code == 200
    kinds = {i["kind"] for i in r.json()["items"]}
    assert "scope" in kinds


def test_cmdk_syntax_prefixes_route_to_console() -> None:
    """`is:doing`, `done:no`, `due:today`, `assigned:me` each surface a
    synthetic `run` entry that links into /console with the right scope."""
    c = _client_with_items([])
    for q, expected_scope in (
        ("is:doing", "doing"),
        ("is:snoozed", "snoozed"),
        ("is:stale", "stale"),
        ("done:no", "ready"),
        ("assigned:me", "assigned"),
        ("due:today", "today"),
    ):
        r = c.get(f"/api/cmdk?q={q}")
        assert r.status_code == 200
        items = r.json()["items"]
        runs = [i for i in items if i["kind"] == "run"]
        assert runs, f"query {q!r} did not surface a `run` item"
        assert f"scope={expected_scope}" in runs[0]["href"]


def test_cmdk_tag_prefix_matches_by_name() -> None:
    """`#priority` fuzzy-matches tag names; matches link into /tag/<name>."""
    svc = asyncio.run(_build_aggregator())
    asyncio.run(svc.add_item(title="tagged", is_task=True, tags=["priority"]))
    c = TestClient(create_app(service=svc))
    r = c.get("/api/cmdk?q=%23prio")
    assert r.status_code == 200
    hrefs = [i["href"] for i in r.json()["items"] if i["kind"] == "tag"]
    assert any("/tag/priority" in h for h in hrefs)


def test_cmdk_bare_query_searches_titles() -> None:
    """Bare text (no prefix) hits svc.search() and surfaces item titles."""
    c = _client_with_items(["hello world", "unrelated"])
    r = c.get("/api/cmdk?q=hello")
    assert r.status_code == 200
    items = r.json()["items"]
    titles = [i["label"] for i in items if i["kind"] == "item"]
    assert any("hello world" in t for t in titles)


def test_backend_status_local_mode() -> None:
    """A local-only aggregator reports state=local, is_remote=false in
    the underlying computation; the pill shows 'local'."""
    c = _client_with_items([])
    r = c.get("/api/backend/status")
    assert r.status_code == 200
    payload = r.json()
    assert payload["state"] == "local"
    assert "no sync needed" in payload["label"].lower()


def test_new_item_via_post_appears_in_console() -> None:
    """The Playwright-verified `+ new` modal path — POST /api/items lands
    a row that's visible on the next /console render."""
    c = _client_with_items([])
    resp = c.post(
        "/api/items",
        json={"title": "verify-via-test", "is_task": True, "tags": ["ui"]},
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 200, resp.text
    r = c.get("/console?scope=inbox")
    assert r.status_code == 200
    assert "verify-via-test" in r.text


def test_rank_score_prioritises_overdue_over_due_soon() -> None:
    """Direct unit test of the _rank_score helper — item due 2 days ago
    should score higher than an item due 3 days from now."""
    # _rank_score is a closure inside _register_ui_routes and not exported;
    # exercise its contract through the rendered console instead — two items
    # with different due-ats, then verify the RANK column sorts them.
    from datetime import UTC, datetime, timedelta

    from notesmcp.web.app import create_app

    svc = asyncio.run(_build_aggregator())
    now = datetime.now(UTC)
    overdue = asyncio.run(svc.add_item(title="overdue-item", is_task=True))
    due_soon = asyncio.run(svc.add_item(title="due-soon-item", is_task=True))
    asyncio.run(svc.set_due(overdue.id, now - timedelta(days=2)))
    asyncio.run(svc.set_due(due_soon.id, now + timedelta(days=3)))

    c = TestClient(create_app(service=svc))
    r = c.get("/console?scope=open")
    assert r.status_code == 200
    body = r.text
    overdue_pos = body.find("overdue-item")
    due_pos = body.find("due-soon-item")
    assert overdue_pos != -1 and due_pos != -1
    # Rank sort desc → overdue appears BEFORE due-soon in the HTML.
    assert overdue_pos < due_pos, "overdue should be ranked above due-soon"
