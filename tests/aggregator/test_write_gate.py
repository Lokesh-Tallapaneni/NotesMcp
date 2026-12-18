"""The write gate: every item mutation passes scope, agent rules, lock, change log and event."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator import _change_log
from notesmcp.aggregator._change_log import _item_state
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import HeldByRuleError, ReadOnlyError, ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.scope import Actor, ScopeError, acting_as
from notesmcp.services import recurrence
from tests.databases import SQLITE_FILE_READ, make_cache

AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")
READER = Actor(prefix="nmk_read", label="reader", scope="read")


@pytest.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.fixture
def agg(cache: UnifiedCache) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


async def _synced(cache: UnifiedCache, item_id: str = "gh-1", source: str = "github") -> str:
    await cache.upsert_item(
        id=item_id,
        source=source,
        external_id=f"{source}#1",
        title="Synced issue",
        body="",
        is_task=True,
        done=False,
    )
    return item_id


# ---------------------------------------------------------------- the gate itself


async def test_a_local_only_write_takes_the_local_lock_and_runs_in_a_transaction(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)
    seen: dict[str, Any] = {}

    async def apply(row: dict[str, Any]) -> str:
        seen["in_transaction"] = cache._db.in_transaction()
        seen["local_locked"] = agg._locks["local"].locked()
        seen["github_locked"] = agg._locks["github"].locked()
        return str(row["id"])

    assert await agg._writes._gated(item, "set_priority", apply, local_only=True) == item
    assert seen == {"in_transaction": True, "local_locked": True, "github_locked": False}


async def test_a_write_that_reaches_the_remote_takes_its_source_lock_outside_a_transaction(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)
    seen: dict[str, Any] = {}

    async def apply(_row: dict[str, Any]) -> None:
        seen["in_transaction"] = cache._db.in_transaction()
        seen["github_locked"] = agg._locks["github"].locked()

    await agg._writes._gated(item, "set_body", apply, local_only=False)
    assert seen == {"in_transaction": False, "github_locked": True}


async def test_the_hold_rule_applies_only_to_writes_that_reach_the_remote(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)

    async def apply(_row: dict[str, Any]) -> bool:
        return True

    with acting_as(AGENT):
        assert await agg._writes._gated(item, "set_priority", apply, local_only=True)
        with pytest.raises(HeldByRuleError):
            await agg._writes._gated(item, "set_body", apply, local_only=False)


async def test_a_failing_local_only_write_rolls_back(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)

    async def apply(_row: dict[str, Any]) -> None:
        await cache.set_priority(item, "high")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await agg._writes._gated(item, "set_priority", apply, local_only=True)
    assert await cache.get_priorities([item]) == {}


# ---------------------------------------------------------------- settings writes (D-5)


async def _local(agg: AggregatorService, title: str = "Local task") -> str:
    return str((await agg.add_item(title=title, is_task=True)).id)


def _rows(changes: list[dict[str, Any]], op: str) -> list[dict[str, Any]]:
    return [c for c in changes if c["op"] == op]


async def test_each_settings_write_is_logged_with_the_actor_and_its_diff(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _local(agg)
    with acting_as(AGENT):
        await agg.pin_item(item)
        await agg.set_priority(item, "high")
        await agg.set_plan(item, "2099-01-02", evening=True)
        await agg.unpin_item(item)
    changes = await cache.list_changes(item_id=item)
    expected = {
        "pin_item": {"pinned": [False, True]},
        "set_priority": {"priority": [None, "high"]},
        "set_plan": {"plan": [None, {"day": "2099-01-02", "evening": True}]},
        "unpin_item": {"pinned": [True, False]},
    }
    for op, diff in expected.items():
        [row] = _rows(changes, op)
        assert row["actor_label"] == "claude-desktop" and row["by_agent"] == 1
        assert json.loads(row["diff"]) == diff


async def test_a_settings_write_that_changes_nothing_is_not_logged(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _local(agg)
    await agg.pin_item(item)
    await agg.pin_item(item)
    assert len(_rows(await cache.list_changes(item_id=item), "pin_item")) == 1


async def test_an_agent_held_on_synced_items_still_sets_their_local_settings(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)
    with acting_as(AGENT):
        await agg.set_priority(item, "urgent")
        await agg.pin_item(item)
        await agg.set_plan(item, "2099-01-02")
        with pytest.raises(HeldByRuleError):
            await agg.set_body(ItemId(item), "rewritten")
        with pytest.raises(ReadOnlyError):
            await agg.update_item(ItemId(item), title="renamed")
    assert await cache.get_priorities([item]) == {item: "urgent"}
    queued = {c["op"] for c in await cache.list_changes(pending_review=True)}
    assert {"set_priority", "pin_item", "set_plan"} <= queued
    assert (await cache.get_item_row(item) or {})["title"] == "Synced issue"


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("pin_item", ()),
        ("unpin_item", ()),
        ("set_priority", ("low",)),
        ("set_plan", ("2099-01-02",)),
    ],
)
async def test_a_reader_key_is_refused_every_settings_write_and_the_refusal_is_logged(
    agg: AggregatorService, cache: UnifiedCache, op: str, args: tuple[Any, ...]
) -> None:
    item = await _local(agg)
    with acting_as(READER), pytest.raises(ScopeError):
        await getattr(agg, op)(item, *args)
    assert _rows(await cache.list_changes(item_id=item), f"refused:{op}:write")
    assert await cache.get_priorities([item]) == {} and await cache.get_pinned_times() == {}


@SQLITE_FILE_READ
async def test_the_event_for_a_settings_write_comes_after_commit(
    agg: AggregatorService, cache: UnifiedCache, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    item = await _local(agg)
    seen: list[tuple[str, object]] = []

    def listener(event: dict[str, Any]) -> None:
        # A second connection sees only committed rows.
        with sqlite3.connect(tmp_path / "u.db") as other:
            level = other.execute(
                "SELECT level FROM item_priorities WHERE item_id = ?", (item,)
            ).fetchone()
        seen.append((event["op"], level[0] if level else None))

    cache.set_change_listener(listener)
    with acting_as(READER), pytest.raises(ScopeError):
        await agg.set_priority(item, "low")
    await agg.set_priority(item, "medium")
    assert seen == [("set_priority", "medium")]


@pytest.mark.parametrize(
    ("op", "args", "field"),
    [
        ("pin_item", (), "pinned"),
        ("set_priority", ("high",), "priority"),
        ("set_plan", ("2099-01-02",), "plan"),
    ],
)
async def test_a_person_reverts_an_agents_settings_change(
    agg: AggregatorService, cache: UnifiedCache, op: str, args: tuple[Any, ...], field: str
) -> None:
    item = await _local(agg)
    with acting_as(AGENT):
        await getattr(agg, op)(item, *args)
    [change] = _rows(await cache.list_changes(pending_review=True), op)
    await agg.revert_change(int(change["id"]))
    after = await _item_state(agg._writes, item, (field,))
    assert after is not None and after[field] == json.loads(change["diff"])[field][0]
    assert (await cache.get_change(int(change["id"])) or {})["review_state"] == "reverted"


async def test_a_folded_edit_and_priority_change_reverts_both(
    agg: AggregatorService, cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await _local(agg, "Before")
    monkeypatch.setattr(_change_log, "current_request_id", lambda: "req-1")
    with acting_as(AGENT):
        await agg.update_item(ItemId(item), title="After")
        await agg.set_priority(item, "low")
    [change] = await cache.list_changes(pending_review=True)
    assert set(json.loads(change["diff"])) == {"title", "priority"}
    await agg.revert_change(int(change["id"]))
    assert (await cache.get_item_row(item) or {})["title"] == "Before"
    assert await cache.get_priorities([item]) == {}


# ---------------------------------------------------------------- repeat


async def test_a_local_repeat_is_logged_with_the_actor_and_can_be_reverted(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _local(agg)
    with acting_as(AGENT):
        await recurrence.set_recurrence(agg, item, "every 2 weeks")
    [change] = _rows(await cache.list_changes(pending_review=True), "set_repeat")
    assert change["actor_label"] == "claude-desktop"
    assert json.loads(change["diff"]) == {"repeat": [None, "weeks:2"]}
    await agg.revert_change(int(change["id"]))
    assert await cache.get_recurrences([item]) == {}


async def test_a_reader_key_is_refused_a_repeat(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _local(agg)
    with acting_as(READER), pytest.raises(ScopeError):
        await recurrence.set_recurrence(agg, item, "daily")
    assert _rows(await cache.list_changes(item_id=item), "refused:set_repeat:write")
    assert await cache.get_recurrences([item]) == {}


async def test_a_repeat_on_a_todoist_task_keeps_the_synced_item_rule(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache, "td-1", "todoist")
    with acting_as(AGENT), pytest.raises(HeldByRuleError):
        await recurrence.set_recurrence(agg, item, "daily")
    with pytest.raises(ValidationError):
        await agg.set_repeat(item, "days:1")


# ---------------------------------------------------------------- dependencies and parent


@pytest.mark.parametrize("method", ["add_dependency", "remove_dependency", "set_item_parent"])
async def test_dependency_and_parent_writes_take_the_local_lock_in_a_transaction(
    agg: AggregatorService,
    cache: UnifiedCache,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
) -> None:
    blocker, blocked = await _local(agg, "Blocker"), await _synced(cache)
    seen: dict[str, bool] = {}
    real = getattr(cache, method)

    async def spy(**kwargs: Any) -> Any:
        seen["local_locked"] = agg._locks["local"].locked()
        seen["in_transaction"] = cache._db.in_transaction()
        return await real(**kwargs)

    monkeypatch.setattr(cache, method, spy)
    if method == "set_item_parent":
        await agg.set_parent(ItemId(blocked), ItemId(blocker))
    else:
        await getattr(agg, method)(ItemId(blocker), ItemId(blocked))
    assert seen == {"local_locked": True, "in_transaction": True}


async def test_an_agent_still_links_synced_items_and_the_change_is_logged_not_reviewable(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    blocker, blocked = await _local(agg, "Blocker"), await _synced(cache)
    with acting_as(AGENT):
        await agg.add_dependency(ItemId(blocker), ItemId(blocked))
        await agg.set_parent(ItemId(blocked), ItemId(blocker))
    changes = await cache.list_changes(item_id=blocked)
    for op in ("add_dependency", "set_parent"):
        [row] = _rows(changes, op)
        assert row["actor_label"] == "claude-desktop" and row["diff"] is None
        with pytest.raises(ValidationError, match="cannot be reverted"):
            await agg.revert_change(int(row["id"]))


async def test_a_reader_key_is_refused_a_dependency(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    blocker, blocked = await _local(agg, "Blocker"), await _local(agg, "Blocked")
    with acting_as(READER), pytest.raises(ScopeError):
        await agg.add_dependency(ItemId(blocker), ItemId(blocked))
    assert _rows(await cache.list_changes(item_id=blocked), "refused:add_dependency:write")
    assert await cache.list_blockers(item_id=blocked) == []


async def test_a_tag_change_reverts_whatever_order_the_tags_come_back_in(
    agg: AggregatorService, cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await _local(agg)
    with acting_as(AGENT):
        await agg.add_tags(ItemId(item), ["beta", "alpha"])
    [change] = _rows(await cache.list_changes(pending_review=True), "add_tags")
    real_names = cache.get_tag_names_for_items

    async def reversed_names(ids: list[str]) -> dict[str, list[str]]:
        return {k: list(reversed(v)) for k, v in (await real_names(ids)).items()}

    monkeypatch.setattr(cache, "get_tag_names_for_items", reversed_names)
    await agg.revert_change(int(change["id"]))
    assert (await real_names([item])).get(item, []) == []


async def test_a_link_unlink_or_reparent_that_changes_nothing_is_not_logged(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    a, b = await _local(agg, "A"), await _local(agg, "B")
    with acting_as(AGENT):
        assert await agg.link_items(from_item_id=a, to_item_id=b, link_type="related_to")
        assert not await agg.link_items(from_item_id=a, to_item_id=b, link_type="related_to")
        assert await agg.unlink_items(from_item_id=a, to_item_id=b, link_type="related_to")
        assert not await agg.unlink_items(from_item_id=a, to_item_id=b, link_type="related_to")
        assert await agg.set_parent(ItemId(a), ItemId(b))
        assert not await agg.set_parent(ItemId(a), ItemId(b))
    changes = await cache.list_changes(item_id=a)
    assert [len(_rows(changes, op)) for op in ("link_items", "unlink_items", "set_parent")] == [
        1,
        1,
        1,
    ]


async def test_a_wiki_link_made_by_hand_takes_over_and_counts_as_a_change(
    cache: UnifiedCache, agg: AggregatorService
) -> None:
    from datetime import UTC, datetime

    from notesmcp.core.models import LinkType

    a, b = await _local(agg, "A"), await _local(agg, "B")
    now = datetime(2026, 12, 7, tzinfo=UTC)
    kind = LinkType.RELATED_TO
    assert await cache.add_link(
        from_item_id=a, to_item_id=b, link_type=kind, now=now, origin="auto"
    )
    assert await cache.add_link(from_item_id=a, to_item_id=b, link_type=kind, now=now)
    assert not await cache.add_link(from_item_id=a, to_item_id=b, link_type=kind, now=now)
