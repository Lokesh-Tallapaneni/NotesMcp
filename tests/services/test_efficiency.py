"""The efficiency changes must return exactly what the slower code did, and do the work once."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.relationships import Graph, Node, downstream, open_blockers, upstream
from notesmcp.security import api_keys as ak
from notesmcp.services import graph as graph_service
from notesmcp.services import items as items_service
from notesmcp.services import nav, search, today
from notesmcp.services import projects as projects_service
from notesmcp.services import tasks as tasks_service
from tests.databases import make_cache
from tests.web.conftest import _build_aggregator, client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _node(item_id: str, *, done: bool = False) -> Node:
    return Node(id=item_id, title=item_id, done=done, source="local")


# ---------------------------------------------------------------- graph index


def _graph() -> Graph:
    nodes = [_node("a"), _node("b"), _node("c", done=True), _node("d")]
    return Graph.build(nodes, [("a", "b"), ("c", "b"), ("b", "d"), ("a", "d")])


def test_blockers_and_blocked_are_sorted_lookups() -> None:
    g = _graph()
    assert g.blockers_of("b") == ("a", "c") and g.blockers_of("d") == ("a", "b")
    assert g.blocked_by("a") == ("b", "d") and g.blocked_by("d") == ()
    assert g.blockers_of("unknown") == () and g.blocked_by("unknown") == ()


def test_open_blockers_skip_done_items() -> None:
    assert [n.id for n in open_blockers(_graph(), "b")] == ["a"]


def test_reachability_follows_the_index_in_both_directions() -> None:
    g = _graph()
    assert {n.id for n in upstream(g, "d")} == {"a", "b", "c"}
    assert {n.id for n in downstream(g, "a")} == {"b", "d"}


def test_edges_to_unknown_items_are_dropped_and_direct_construction_is_indexed() -> None:
    built = Graph.build([_node("a"), _node("b")], [("a", "b"), ("a", "ghost")])
    assert built.blocked_by("a") == ("b",)
    direct = Graph(nodes={"a": _node("a"), "b": _node("b")}, blocks=frozenset({("a", "b")}))
    assert direct.blockers_of("b") == ("a",)


# ---------------------------------------------------------------- SQL counts match row loads


async def _seed(agg: AggregatorService) -> None:
    project = await agg.create_project("P")
    now = datetime.now(UTC)
    await agg.add_item(title="due soon", is_task=True, due_at=now + timedelta(seconds=30))
    await agg.add_item(title="due later", is_task=True, due_at=now + timedelta(days=9))
    await agg.add_item(title="note", is_task=False)
    done = await agg.add_item(title="finished", is_task=True)
    await agg.mark_done(done.id)
    hidden = await agg.add_item(title="hidden", is_task=True)
    await agg.archive_item(hidden.id)
    sleepy = await agg.add_item(title="sleepy", is_task=True)
    await agg.snooze(sleepy.id, now + timedelta(days=3))
    await agg.add_item(title="filed", is_task=True, project_id=project.id)


@pytest.mark.parametrize(
    "filters",
    [
        {},
        {"is_task": True},
        {"is_task": True, "done": False},
        {"include_archived": True},
        {"include_snoozed": True},
        {"is_task": True, "done": True, "include_archived": True},
        {"no_project": True},
        {"has_due": True},
    ],
)
async def test_counting_in_sql_matches_loading_the_rows(
    agg: AggregatorService, filters: dict[str, Any]
) -> None:
    await _seed(agg)
    rows = await agg.cache.find_item_rows(limit=10_000, **filters)
    assert await agg.cache.count_item_rows(**filters) == len(rows)


async def test_a_due_before_count_matches_too(agg: AggregatorService) -> None:
    await _seed(agg)
    cutoff = datetime.now(UTC) + timedelta(days=1)
    rows = await agg.cache.find_item_rows(is_task=True, done=False, due_before=cutoff, limit=10_000)
    count = await agg.cache.count_item_rows(is_task=True, done=False, due_before=cutoff)
    assert count == len(rows) == 1


async def test_listing_titles_matches_the_titles_of_the_rows(agg: AggregatorService) -> None:
    await _seed(agg)
    rows = await agg.cache.find_item_rows(limit=2000)
    assert await agg.cache.list_item_titles(limit=2000) == [str(r["title"]) for r in rows]
    assert len(await agg.cache.list_item_titles(limit=2)) == 2


async def test_the_sidebar_counts_due_today_without_loading_rows(agg: AggregatorService) -> None:
    await _seed(agg)
    counts = await nav.nav_counts(agg)
    assert counts["today"] == 1 and counts["tasks"] == 4 and counts["notes"] == 1


# ---------------------------------------------------------------- completed counts


async def test_completed_counts_split_this_week_from_last_week(agg: AggregatorService) -> None:
    finished = [await agg.add_item(title=f"t{n}", is_task=True) for n in range(3)]
    for item in finished[:2]:
        await agg.mark_done(item.id)
    open_item = await agg.add_item(title="still open", is_task=True)
    view = await today.today_view(agg)
    assert view["week"]["done"] == 2 and view["week"]["done_last_week"] == 0
    assert view["week"]["open"] == 2 and open_item.id


async def test_a_task_completed_last_week_counts_only_in_last_week(agg: AggregatorService) -> None:
    item = await agg.add_item(title="old win", is_task=True)
    await agg.mark_done(item.id)
    # Midday on the Saturday of last week, whichever weekday the test runs on (8 days back is two
    # weeks ago when it runs on a Monday).
    today_utc = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    monday = today_utc - timedelta(days=today_utc.weekday())
    long_ago = (monday - timedelta(days=2)).isoformat()
    conn = agg.cache._require_conn()
    await conn.execute("UPDATE items SET done_at = ? WHERE id = ?", (long_ago, str(item.id)))
    view = await today.today_view(agg)
    assert view["week"]["done"] == 0 and view["week"]["done_last_week"] == 1


# ---------------------------------------------------------------- one graph read per view


async def _count_graph_reads(agg: AggregatorService, run: Any) -> int:
    reads = 0
    original = agg.cache.list_relationship_rows

    async def counting() -> Any:
        nonlocal reads
        reads += 1
        return await original()

    agg.cache.list_relationship_rows = counting  # type: ignore[method-assign]
    try:
        await run()
    finally:
        agg.cache.list_relationship_rows = original  # type: ignore[method-assign]
    return reads


async def test_the_tree_and_map_view_reads_the_items_once(agg: AggregatorService) -> None:
    await _seed(agg)
    assert await _count_graph_reads(agg, lambda: graph_service.graph_view(agg)) == 1


async def test_the_item_page_reads_the_items_once_and_still_reports_who_it_waits_on(
    agg: AggregatorService,
) -> None:
    blocker = await agg.add_item(title="blocker", is_task=True)
    blocked = await agg.add_item(title="blocked", is_task=True)
    await agg.add_dependency(blocker.id, blocked.id)
    reads = await _count_graph_reads(agg, lambda: items_service.item_view(agg, str(blocked.id)))
    assert reads == 1
    view = await items_service.item_view(agg, str(blocked.id))
    assert view["status"] == "waiting" and len(view["relationships"].waits_on) == 1


async def test_views_reuse_the_graph_until_the_database_changes(agg: AggregatorService) -> None:
    await _seed(agg)
    assert await _count_graph_reads(agg, lambda: tasks_service.tasks_view(agg)) == 1
    assert await _count_graph_reads(agg, lambda: today.today_view(agg)) == 0
    assert await _count_graph_reads(agg, lambda: graph_service.graph_view(agg)) == 0


@pytest.mark.parametrize("write", ["add", "done", "dependency", "archive"])
async def test_any_write_rebuilds_the_graph(agg: AggregatorService, write: str) -> None:
    blocker = await agg.add_item(title="blocker", is_task=True)
    blocked = await agg.add_item(title="blocked", is_task=True)
    await graph_service.graph_view(agg)
    if write == "add":
        await agg.add_item(title="new", is_task=True)
    elif write == "done":
        await agg.mark_done(blocker.id)
    elif write == "dependency":
        await agg.add_dependency(blocker.id, blocked.id)
    else:
        await agg.archive_item(blocker.id)
    assert await _count_graph_reads(agg, lambda: graph_service.graph_view(agg)) == 1
    view = await graph_service.graph_view(agg)
    by_id = {n["id"]: n for n in view["items"]}
    expected = {
        "add": lambda: len(by_id) == 3,
        "done": lambda: by_id[str(blocker.id)]["status"] == "done",
        "dependency": lambda: by_id[str(blocked.id)]["status"] == "waiting",
        "archive": lambda: str(blocker.id) not in by_id,
    }
    assert expected[write]()


@pytest.mark.sqlite_only(reason="writes from a second sqlite3 process")
async def test_a_write_from_another_process_rebuilds_the_graph(tmp_path: Any) -> None:
    import sqlite3

    from notesmcp.aggregator.build import build_sources
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

    path = tmp_path / "shared.db"
    cache = make_cache(str(path))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    file_agg = AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )
    try:
        item = await file_agg.add_item(title="shared", is_task=True)
        await graph_service.graph_view(file_agg)
        other = sqlite3.connect(path)
        other.execute("UPDATE items SET done = 1 WHERE id = ?", (str(item.id),))
        other.commit()
        other.close()
        view = await graph_service.graph_view(file_agg)
    finally:
        await cache.close()
    assert [n["status"] for n in view["items"]] == ["done"]


async def test_the_item_page_of_an_archived_item_still_works(agg: AggregatorService) -> None:
    item = await agg.add_item(title="gone", is_task=True)
    await agg.archive_item(item.id)
    view = await items_service.item_view(agg, str(item.id))
    assert not view["relationships"].waits_on


# ---------------------------------------------------------------- today shapes only listed rows


async def test_today_shapes_listed_tasks_and_still_counts_every_open_one(
    agg: AggregatorService,
) -> None:
    now = datetime.now(UTC)
    project = await agg.create_project("P")
    due = await agg.add_item(title="due now", is_task=True, due_at=now + timedelta(seconds=30))
    await agg.add_tags(due.id, ["urgent-ish"])
    await agg.cache.set_priority(str(due.id), "high")
    blocker = await agg.add_item(title="blocker", is_task=True, project_id=project.id)
    waiting = await agg.add_item(title="later", is_task=True, project_id=project.id)
    await agg.add_dependency(blocker.id, waiting.id)
    asked: list[str] = []
    original = today.tag_names

    async def recording(agg: AggregatorService, ids: list[str]) -> Any:
        asked.extend(ids)
        return await original(agg, ids)

    today.tag_names = recording  # type: ignore[assignment]
    try:
        view = await today.today_view(agg)
    finally:
        today.tag_names = original
    [row] = [r for r in view["act_now"] if r["id"] == str(due.id)]
    assert row["tag_names"] == ["urgent-ish"] and row["priority"] == "high"
    assert set(asked) == {str(due.id)}
    assert view["week"]["open"] == 3
    [p] = [b for b in view["by_project"] if b["project"] == "P"]
    assert p["open"] == 2 and p["waiting"] == 1


# ---------------------------------------------------------------- list views skip bodies


async def _item_selects(agg: AggregatorService, run: Any) -> list[str]:
    """The SELECTs over ``items`` that ``run`` issues, except short pages (at most 100 rows)."""
    conn = agg.cache._require_conn()
    seen: list[str] = []
    original = conn.execute

    def recording(sql: str, parameters: Any = None) -> Any:
        short = sql.endswith("LIMIT ? OFFSET ?") and 0 <= int(parameters[-2]) <= 100
        if sql.lstrip().upper().startswith("SELECT") and " FROM items" in sql and not short:
            seen.append(sql)
        return original(sql, parameters)

    conn.execute = recording  # type: ignore[method-assign]
    try:
        await run()
    finally:
        conn.execute = original  # type: ignore[method-assign]
    return seen


@pytest.mark.parametrize(
    "view",
    [
        lambda agg: today.today_view(agg),
        lambda agg: today.close_the_day(agg),
        lambda agg: tasks_service.tasks_view(agg),
        lambda agg: nav.nav_counts(agg),
    ],
    ids=["today", "close-the-day", "tasks", "nav-counts"],
)
@pytest.mark.sqlite_only(
    reason="counts statements through SQLite's own connection; the SQL is the same on Postgres"
)
async def test_list_views_never_load_item_bodies(agg: AggregatorService, view: Any) -> None:
    await _seed(agg)
    selects = await _item_selects(agg, lambda: view(agg))
    assert selects
    assert not [s for s in selects if s.startswith("SELECT * FROM items")], selects


@pytest.mark.sqlite_only(
    reason="counts statements through SQLite's own connection; the SQL is the same on Postgres"
)
async def test_the_project_view_loads_no_bodies_and_still_lists_its_notes(
    agg: AggregatorService,
) -> None:
    project = await agg.create_project("P")
    await agg.add_item(title="plan", body="long " * 500, is_task=False, project_id=project.id)
    selects = await _item_selects(agg, lambda: projects_service.project_view(agg, str(project.id)))
    assert not [s for s in selects if s.startswith("SELECT * FROM items")], selects
    view = await projects_service.project_view(agg, str(project.id))
    assert [n["title"] for n in view["notes"]] == ["plan"]


# ---------------------------------------------------------------- source cards


async def test_source_cards_skip_the_per_source_count_on_request(agg: AggregatorService) -> None:
    full = await agg.list_sources()
    light = await agg.list_sources(with_counts=False)
    assert [c.name for c in full] == [c.name for c in light]
    assert all(c.assigned_to_me == 0 for c in light)
    assert [c.items_total for c in full] == [c.items_total for c in light]


# ---------------------------------------------------------------- bulk accept


def _agent_edit_headers(client: TestClient) -> dict[str, str]:  # noqa: F811
    token = asyncio.run(ak.mint(client.app.state.service.cache, label="bot", scope="write")).token
    return {**H, "Authorization": f"Bearer {token}"}


def test_accept_all_accepts_every_agent_change_and_names_them(client: TestClient) -> None:  # noqa: F811
    ids = [
        client.post("/api/v1/items", json={"title": f"T{n}", "is_task": True}, headers=H).json()[
            "id"
        ]
        for n in range(3)
    ]
    agent = _agent_edit_headers(client)
    for item in ids:
        client.patch(f"/api/v1/items/{item}", json={"title": "agent"}, headers=agent)
    client.patch(f"/api/v1/items/{ids[0]}", json={"title": "mine"}, headers=H)
    waiting = client.get("/api/v1/changes?review=pending").json()["items"]
    assert len(waiting) == 3
    done = client.post("/api/v1/changes/accept-all", json={}, headers=H)
    assert done.json() == {"accepted": 3, "change_ids": [c["id"] for c in waiting]}
    assert client.get("/api/v1/changes?review=pending").json() == {
        "total": 0,
        "next_cursor": None,
        "limit": 50,
        "items": [],
        "names": {},
    }
    again = client.post("/api/v1/changes/accept-all", json={}, headers=H)
    assert again.json() == {"accepted": 0, "change_ids": []}


def test_the_bulk_accept_respects_its_limit_and_leaves_the_rest(client: TestClient) -> None:  # noqa: F811
    item = client.post("/api/v1/items", json={"title": "T", "is_task": True}, headers=H).json()[
        "id"
    ]
    agent = _agent_edit_headers(client)
    for n in range(3):
        client.patch(f"/api/v1/items/{item}", json={"title": f"edit {n}"}, headers=agent)
    cache = client.app.state.service.cache
    assert len(asyncio.run(cache.accept_unreviewed_changes(limit=2))) == 2
    assert client.get("/api/v1/changes?review=pending").json()["total"] == 1


# ---------------------------------------------------------------- did you mean


async def test_did_you_mean_still_suggests_from_titles(agg: AggregatorService) -> None:
    await agg.add_item(title="Quarterly planning", is_task=True)
    suggestion, count = await search.did_you_mean(agg, "quartrly", None)
    assert (suggestion, count) == ("quarterly", 1)
    assert await search.did_you_mean(agg, "zzzzzzzz", None) == (None, None)


async def test_a_one_word_query_is_not_searched_again_to_check_its_spelling(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The page just searched "quartrly" and found nothing; only the candidates are searched.
    await agg.add_item(title="Quarterly planning", is_task=True)
    searched: list[str] = []
    real_search = agg.search

    async def spy(text: str, *args: Any, **kwargs: Any) -> Any:
        searched.append(text)
        return await real_search(text, *args, **kwargs)

    monkeypatch.setattr(agg, "search", spy)
    assert (await search.did_you_mean(agg, "quartrly", None))[0] == "quarterly"
    assert searched == ["quarterly"]


@pytest.mark.parametrize(
    ("title", "typed"), [("Pay the rent", "PAY THE"), ("Äpfel kaufen", "äPFEL KAU")]
)
async def test_the_substring_fallback_ignores_case_in_any_script(
    agg: AggregatorService, title: str, typed: str
) -> None:
    await agg.add_item(title=title, is_task=True)
    rows = await agg.cache._list_matching(typed, limit=5, source=None)
    assert [r["title"] for r in rows] == [title]


async def test_a_word_that_finds_items_gets_no_other_spelling(agg: AggregatorService) -> None:
    # "report OR" found nothing because of the OR, never because of how report is spelled.
    await agg.add_item(title="Quarterly report", is_task=True)
    await agg.add_item(title="Export the ledger", is_task=True)
    assert await search.did_you_mean(agg, "report OR", None) == (None, None)


async def test_the_spelling_vocabulary_is_read_once_until_a_title_changes(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await agg.add_item(title="Quarterly planning", is_task=True)
    reads: list[int] = []
    real = agg.cache.list_item_titles

    async def counted(*, limit: int) -> list[str]:
        reads.append(limit)
        return await real(limit=limit)

    monkeypatch.setattr(agg.cache, "list_item_titles", counted)
    assert (await search.did_you_mean(agg, "quartrly", None))[0] == "quarterly"
    assert (await search.did_you_mean(agg, "quartrly", None))[0] == "quarterly"
    assert len(reads) == 1
    await agg.update_item(item.id, title="Yearly planning")
    assert (await search.did_you_mean(agg, "yearlly", None))[0] == "yearly"
    assert len(reads) == 2


@pytest.mark.parametrize(
    ("title", "typed"), [("Pay the rent", "PAY THE"), ("Äpfel kaufen", "äPFEL KAU")]
)
async def test_the_title_fallback_follows_renames_and_deletes(
    agg: AggregatorService, title: str, typed: str
) -> None:
    item = await agg.add_item(title="Something else", is_task=True)
    found = await agg.cache._list_matching(typed, limit=5, source=None, title_only=True)
    assert found == []
    await agg.update_item(item.id, title=title)
    found = await agg.cache._list_matching(typed, limit=5, source=None, title_only=True)
    assert [r["title"] for r in found] == [title]
    await agg.update_item(item.id, title="Gone")
    assert await agg.cache._list_matching(typed, limit=5, source=None, title_only=True) == []
