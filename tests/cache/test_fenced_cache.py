"""A fenced copy of the cache answers only for rows inside the fence's projects."""

from __future__ import annotations

import ast
import json
import pathlib
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.fence import Fence
from notesmcp.core.models import LinkType
from tests.databases import make_cache

FENCE = Fence(roots=(("pa", "write"),), read=frozenset({"pa"}), write=frozenset({"pa"}))

# Tables whose rows belong to an item, a project or a record: a read of one on a caller's behalf
# keeps to the caller's fence.
SCOPED_TABLES = (
    "items", "projects", "item_tags", "item_links", "dependencies", "item_changes",
    "item_mentions", "attachments", "comments", "comment_mentions", "item_assignees", "item_plans",
    "item_priorities", "item_recurrence", "item_numbers", "pinned_items", "project_people",
    "project_stars", "project_targets", "project_updates", "records", "record_types",
    "record_changes", "record_events", "record_violations", "record_failures", "record_refs",
    "record_item_links",
    "record_type_versions", "item_archived_at", "item_remote_keys",
    "item_wikilinks", "item_title_aliases",
)  # fmt: skip
_SCOPED_SQL = re.compile(r"\b(?:FROM|JOIN)\s+(?:" + "|".join(SCOPED_TABLES) + r")\b")
# A function is fenced when its code names one of these, or calls a function that is.
_FENCE_NAMES = {"_fence", "fence_sql", "fenced_items_sql", "fenced_records_sql", "in_fence"}

_EXPORT = "export: the route requires an unfenced key (require_unfenced)"
_SYNC = "sync or upkeep, never on a caller's behalf"
_WRITE_STEP = "a step of a write, given the writer connection"
# Reads that see every row on purpose, each with why.
UNFENCED_READS = {
    "_assignees.list_assignees": _EXPORT,
    "_catalog.count_synced_items_with_tag": _SYNC,
    "_catalog.get_project_by_external": "sync maps a source's project to its row",
    "_catalog.list_project_descendants": "builds a key's fence from its project roots",
    "_catalog._tag_item_ids": "merging and renaming tags (person admin, unfenced)",
    "_comments.list_all_kept_comments": _EXPORT,
    "_item_numbers.item_id_by_number": _WRITE_STEP,
    "_project_people.index_mentions": _WRITE_STEP,
    "_project_people.list_all_local_people": _EXPORT,
    "_project_updates.list_all_project_updates": _EXPORT,
    "_project_updates.list_project_stars": _EXPORT,
    "_purge._remove_items": _SYNC,
    "_purge.list_archived_local_ids": _SYNC,
    "_purge.mark_archiving": _WRITE_STEP,
    "_record_history.list_all_type_versions": _EXPORT,
    "_record_history.get_type_edit_stamp": "a type edit's staleness check, after its project check",
    "_record_links.list_all_record_item_links": _EXPORT,
    "_records.list_all_record_types": _EXPORT,
    "_records.list_all_records": _EXPORT,
    "_relationships.has_dep_cycle": "checks a dependency write against the whole graph",
    "_relationships.is_self_or_ancestor": "checks a parent write against the whole tree",
    "_search.get_fts_status": "server health: index counts only",
    "_types.search_filters_sql": "builds a WHERE clause; its callers add the fence",
    "_webhooks.count_changes_after": "webhooks: person admin key only, server-wide",
    "_webhooks.list_changes_after": "webhooks: person admin key only, server-wide",
    "_record_events.get_log_ends": "the logs' last ids, no row: where a delivery pass stops",
    "_wikilinks._connect": _WRITE_STEP,
    "_wikilinks.connect_wikilinks": _WRITE_STEP,
    "_wikilinks.index_stored_wikilinks": _SYNC,
    "_wikilinks.index_wikilinks": _WRITE_STEP,
    "_wikilinks.keep_old_title": _WRITE_STEP,
    "automation_agents.count_changes_in_runs": "agent runs: person admin key only, server-wide",
    "automations._start_records": _WRITE_STEP,
    "_project_people.index_stored_mentions": _SYNC,
    "unified.get_item_by_external": "sync maps a source's item to its row",
    "unified.get_items_by_external_ids": "sync maps a source's items to their rows",
}


@pytest.fixture
async def cache(tmp_path: pathlib.Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    for pid in ("pa", "pb"):
        await c.upsert_project(id=pid, source="local", external_id=None, name=pid.upper())
    for iid, project in (("a1", "pa"), ("a2", "pa"), ("b1", "pb"), ("inbox", None)):
        await c.upsert_item(
            id=iid,
            source="local",
            external_id=None,
            title=f"shared word {iid}",
            body="shared word",
            is_task=True,
            project_id=project,
        )
    yield c
    await c.close()


async def test_fenced_lists_hide_outside_rows(cache: UnifiedCache) -> None:
    fenced = cache.get_fenced_copy(FENCE)
    assert {r["id"] for r in await fenced.find_item_rows()} == {"a1", "a2"}
    assert [p["id"] for p in await fenced.list_project_rows()] == ["pa"]
    assert await fenced.count_item_rows() == 2
    assert await cache.count_item_rows() == 4


async def test_fenced_get_item_row_returns_none_outside(cache: UnifiedCache) -> None:
    fenced = cache.get_fenced_copy(FENCE)
    assert (await fenced.get_item_row("a1")) is not None
    assert await fenced.get_item_row("b1") is None
    assert await fenced.get_project_row("pb") is None
    assert [r["id"] for r in await fenced.get_item_rows_by_ids(["a1", "b1"])] == ["a1"]


async def test_inbox_items_outside_every_fence(cache: UnifiedCache) -> None:
    assert await cache.get_fenced_copy(FENCE).get_item_row("inbox") is None
    empty = Fence(roots=(), read=frozenset(), write=frozenset())
    assert await cache.get_fenced_copy(empty).find_item_rows() == []


async def test_links_to_outside_items_are_left_out(cache: UnifiedCache) -> None:
    now = datetime.now(UTC)
    await cache.add_link(from_item_id="a1", to_item_id="b1", link_type=LinkType.RELATED_TO, now=now)
    await cache.add_link(from_item_id="a1", to_item_id="a2", link_type=LinkType.RELATED_TO, now=now)
    outgoing = await cache.get_fenced_copy(FENCE).list_links_from("a1")
    assert [r["to_item_id"] for r in outgoing] == ["a2"]


async def test_fenced_record_reads_follow_type_project(cache: UnifiedCache) -> None:
    kinds = {}
    for project in ("pa", "pb"):
        kinds[project] = await cache.records.create_record_type(
            project_id=project,
            name="Kind",
            purpose="p",
            schema_json=json.dumps({"name": "Kind"}),
            summary_fields=["name"],
            key_fields=["name"],
            mode="enforce",
            author="tester",
        )
    outside = await cache.records.insert_record(
        type_id=kinds["pb"]["id"],
        project_id="pb",
        data_json="{}",
        key_norm=None,
        author="tester",
        validated_version=1,
    )
    fenced = cache.get_fenced_copy(FENCE)
    assert await fenced.records.get_record_type(kinds["pb"]["id"]) is None
    assert await fenced.records.get_record(outside["id"]) is None
    assert await fenced.records.list_record_types("pb") == []
    assert await fenced.records.list_record_type_projects() == ["pa"]


async def test_search_hits_stay_inside_fence(cache: UnifiedCache) -> None:
    hits = await cache.get_fenced_copy(FENCE).search_item_rows("shared")
    assert {r["id"] for r in hits} == {"a1", "a2"}


async def test_fenced_copy_is_reused_and_shares_writes(cache: UnifiedCache) -> None:
    fenced = cache.get_fenced_copy(FENCE)
    assert cache.get_fenced_copy(FENCE) is fenced
    await cache.upsert_item(
        id="a3", source="local", external_id=None, title="late", project_id="pa"
    )
    assert (await fenced.get_item_row("a3")) is not None


async def test_what_an_outside_item_carries_stays_hidden(cache: UnifiedCache) -> None:
    await cache.upsert_tag(id="t1", name="urgent")
    for item in ("a1", "b1"):
        await cache.add_item_tag(item_id=item, tag_id="t1")
        await cache.set_priority(item, "high")
        await cache.set_plan(item, "2026-12-18")
        await cache.set_recurrence(item, "daily")
        await cache.set_assignee(item, "p1")
        await cache.record_item_change(
            item_id=item, op="add_item", actor_prefix="nmcp_bot", actor_label="Bot",
            request_id=None, by_agent=True,
        )  # fmt: skip
    outside = await cache.add_kept_comment(
        "item", "b1", author=("nmcp_bot", "Bot", "agent"), body="hi", at="2026-12-18",
        mentions=(),
    )  # fmt: skip
    await cache.set_project_target("pb", datetime(2026, 12, 31, tzinfo=UTC))
    both = ["a1", "b1"]
    fenced = cache.get_fenced_copy(FENCE)
    assert await fenced.get_item_tag_ids("b1") == []
    assert set(await fenced.get_tag_ids_for_items(both)) == {"a1"}
    assert set(await fenced.get_tag_names_for_items(both)) == {"a1"}
    assert set(await fenced.get_priorities(both)) == {"a1"}
    assert set(await fenced.get_priorities()) == {"a1"}
    assert set(await fenced.get_plans(both)) == {"a1"}
    assert set(await fenced.get_recurrences(both)) == {"a1"}
    assert set(await fenced.get_assignees(both)) == {"a1"}
    assert set(await fenced.get_latest_changes_by_ids(both)) == {"a1"}
    assert set(await fenced.get_creators_by_ids(both)) == {"a1"}
    assert (await fenced.get_last_change_by_actor())["nmcp_bot"]["item_id"] == "a1"
    assert await fenced.get_kept_comment(outside.id) is None
    assert await fenced.list_kept_comments("item", "b1", limit=10) == []
    assert await fenced.list_project_targets() == []
    # The unfenced cache still sees both.
    assert set(await cache.get_priorities(both)) == {"a1", "b1"}
    assert (await cache.get_last_change_by_actor())["nmcp_bot"]["item_id"] == "b1"
    assert await cache.get_kept_comment(outside.id) is not None
    assert len(await cache.list_project_targets()) == 1


async def test_an_outside_records_history_stays_hidden(cache: UnifiedCache) -> None:
    kind = await cache.records.create_record_type(
        project_id="pb", name="Kind", purpose="p", schema_json=json.dumps({"name": "Kind"}),
        summary_fields=["name"], key_fields=["name"], mode="enforce", author="tester",
    )  # fmt: skip
    record = await cache.records.insert_record(
        type_id=kind["id"], project_id="pb", data_json="{}", key_norm=None, author="tester",
        validated_version=1,
    )  # fmt: skip
    await cache.records.set_record_violations(record["id"], kind["id"], 1, [{"path": "name"}])
    fenced = cache.get_fenced_copy(FENCE)
    assert await fenced.records.list_type_versions(kind["id"]) == []
    assert await fenced.records.get_record_violations(record["id"]) == []
    assert await fenced.records.get_violations_by_ids([record["id"]]) == {}
    assert await cache.records.get_record_violations(record["id"]) == [{"path": "name"}]


def _sql_in(node: ast.AST) -> str:
    """The string literals of ``node`` (SQL and its f-string parts; comments are not code)."""
    return " ".join(
        c.value for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str)
    )


def _names_in(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            found.add(n.id)
        elif isinstance(n, ast.Attribute):
            found.add(n.attr)
    return found


def _unfenced_scoped_reads() -> set[str]:
    reads: dict[str, ast.AST] = {}
    writes_named: set[str] = set()
    for path in sorted((pathlib.Path(__file__).parents[2] / "src/notesmcp/cache").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if any(isinstance(d, ast.Name) and d.id == "writes" for d in node.decorator_list):
                writes_named.add(node.name)
                continue
            reads[f"{path.stem}.{node.name}"] = node
    fenced = {
        k
        for k, node in reads.items()
        if _names_in(node) & _FENCE_NAMES
        # takes the fence clause from its caller
        or "fence_params" in {a.arg for a in ast.walk(node) if isinstance(a, ast.arg)}
    }
    while True:
        by_name = {k.split(".", 1)[1] for k in fenced}
        more = {k for k, node in reads.items() if k not in fenced and _names_in(node) & by_name}
        if not more:
            break
        fenced |= more
    return {k for k, node in reads.items() if k not in fenced and _SCOPED_SQL.search(_sql_in(node))}


def test_every_scoped_read_is_fenced_or_listed_with_a_reason() -> None:
    assert _unfenced_scoped_reads() == set(UNFENCED_READS)
    assert all(UNFENCED_READS.values())


def test_a_comment_naming_the_fence_does_not_fence_a_read(tmp_path: pathlib.Path) -> None:
    code = (
        "async def get_rows(self):\n"
        "    # the fence is applied elsewhere\n"
        "    return await self._db.fetch_all('SELECT * FROM item_tags')\n"
    )
    node = ast.parse(code).body[0]
    assert _SCOPED_SQL.search(_sql_in(node)) and not _names_in(node) & _FENCE_NAMES
