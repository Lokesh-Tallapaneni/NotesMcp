"""Hooks: a sync reaches History, live updates and wikilinks; source and body events."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio

from notesmcp.aggregator.hook_runner import HookRunner
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.change_log import actor_kind
from notesmcp.core.errors import ConfigError
from notesmcp.core.sync_changes import SyncChanges
from notesmcp.credentials.store import CredentialStore
from notesmcp.hooks.contract import (
    HookContext,
    HookSpec,
    SourceChanged,
    SyncFinished,
    on_source,
    on_sync,
)
from notesmcp.hooks.discovery import discover_hooks
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState
from tests.databases import make_cache


class _Upstream(BaseSource):
    """A provider whose upstream is ``rows``; a sync writes them all and removes the rest."""

    is_remote = True
    identity = ""

    def __init__(self, cache: UnifiedCache, rows: list[dict[str, Any]]) -> None:
        self.name = "github"
        self.rows = rows
        self._store = cache.get_source_store("github")

    async def sync(self, *, since: Any, identity: Any) -> SyncResult:
        listed = {str(r["external_id"]) for r in self.rows}
        async with self._store.transaction():
            for row in self.rows:
                await self._store.upsert_item(**row)
        gone = await self._store.remove_missing_upstream(listed)
        return SyncResult(
            items_upserted=len(self.rows), items_deleted=len(gone), duration_ms=0, outcome="ok"
        )

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=None,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


@pytest_asyncio.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _service(cache: UnifiedCache, source: _Upstream, **settings: Any) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources={"github": source},
        settings=Settings(**settings),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


def _row(external_id: str, title: str, **fields: Any) -> dict[str, Any]:
    return {"external_id": external_id, "title": title, "is_task": True, **fields}


async def _id_of(cache: UnifiedCache, external_id: str) -> str:
    row = await cache.get_item_by_external(source="github", external_id=external_id)
    assert row is not None
    return str(row["id"])


# --- the store records the changes -------------------------------------------------------


async def test_the_store_records_creates_edits_completions_and_deletes(cache: UnifiedCache) -> None:
    store = cache.get_source_store("github")
    first = await store.upsert_item(**_row("a", "Pay rent"))
    await store.upsert_item(**_row("b", "Mine", assigned_to_me=True))
    changes = store.take_changes()
    assert changes.created == (first, await _id_of(cache, "b"))
    assert changes.assigned == (await _id_of(cache, "b"),)

    await store.upsert_item(**_row("a", "Pay rent"))
    assert not store.take_changes(), "an unchanged re-sync changes nothing"

    await store.upsert_item(**_row("a", "Pay the rent", done=True))
    changes = store.take_changes()
    assert changes.updated == (first,) and changes.completed == (first,)
    assert dict(changes.diffs[first]) == {
        "title": ("Pay rent", "Pay the rent"),
        "done": (False, True),
    }

    await store.upsert_item(**_row("a", "Pay the rent", done=False))
    assert store.take_changes().reopened == (first,)

    await store.remove_by_external_id(["a"])
    assert store.take_changes().deleted == (first,)


async def test_an_item_created_and_removed_in_one_sync_is_only_deleted(cache: UnifiedCache) -> None:
    store = cache.get_source_store("github")
    item_id = await store.upsert_item(**_row("a", "Brief"))
    await store.remove_by_external_id(["a"])
    changes = store.take_changes()
    assert changes.created == () and changes.deleted == (item_id,)


async def test_a_placeholder_filled_in_by_a_sync_counts_as_created(cache: UnifiedCache) -> None:
    store = cache.get_source_store("github")
    item_id = await store.ensure_placeholder("o/r#9", title="#9", external_url=None)
    assert not store.take_changes(), "a placeholder is not an item yet"
    await store.upsert_item(**_row("o/r#9", "Real issue"))
    assert store.take_changes().created == (item_id,)


async def test_an_edit_undone_in_the_same_window_leaves_no_diff(cache: UnifiedCache) -> None:
    store = cache.get_source_store("github")
    await store.upsert_item(**_row("a", "One"))
    store.take_changes()
    await store.upsert_item(**_row("a", "Two"))
    await store.upsert_item(**_row("a", "One"))
    assert store.take_changes().updated == ()


# --- discovery, settings and the runner ------------------------------------------------------


def test_the_built_in_hooks_are_found_by_scanning_and_are_on() -> None:
    specs = {spec.name: spec for spec in discover_hooks()}
    assert set(specs) >= {
        "assigned_delta",
        "ui_refresh",
        "wikilinks",
        "wikilinks_on_write",
        "sync_on_connect",
    }
    assert all(spec.default_enabled for spec in specs.values())


def _write_package(root: Path, name: str, modules: dict[str, str]) -> str:
    package = root / name
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    for module, text in modules.items():
        (package / f"{module}.py").write_text(text, encoding="utf-8")
    return name


_HOOK = (
    "from notesmcp.hooks import on_sync\n"
    "@on_sync(name={name!r})\n"
    "async def run(event, ctx):\n"
    "    return None\n"
)


def test_two_hooks_with_one_name_stop_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    package = _write_package(
        tmp_path, "dup_hooks", {"a": _HOOK.format(name="same"), "b": _HOOK.format(name="same")}
    )
    with pytest.raises(ConfigError, match="same"):
        discover_hooks(package)


def test_a_hook_file_without_a_hook_stops_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    package = _write_package(tmp_path, "empty_hooks", {"stray": "VALUE = 1\n"})
    with pytest.raises(ConfigError, match="declares no HookSpec"):
        discover_hooks(package)


@pytest.mark.parametrize(
    ("settings", "default", "on"),
    [
        ({}, True, True),
        ({}, False, False),
        ({"hooks": {"wikilinks": False}}, True, False),
        ({"hooks": {"wikilinks": True}}, False, True),
        ({"hooks": {"wikilinks": True}, "hooks_disabled": "ui_refresh, wikilinks"}, True, False),
    ],
)
def test_a_hook_is_switched_on_and_off_by_name(
    settings: dict[str, Any], default: bool, on: bool
) -> None:
    assert Settings(**settings).hook_enabled("wikilinks", default=default) is on


def _event(outcome: str = "ok") -> SyncFinished:
    changes = SyncChanges(created=("x",))
    return SyncFinished("github", outcome, changes, datetime.now(UTC))  # type: ignore[arg-type]


async def test_a_failing_slow_or_broken_hook_never_stops_the_next() -> None:
    ran: list[str] = []

    @on_sync(name="boom", order=1)
    async def boom(event: SyncFinished, ctx: HookContext) -> None:
        raise RuntimeError("boom")

    @on_sync(name="slow", order=2, timeout_secs=0.01)
    async def slow(event: SyncFinished, ctx: HookContext) -> None:
        await asyncio.sleep(5)

    @on_sync(name="bad_when", order=3, when=lambda e: 1 / 0 > 0)
    async def bad_when(event: SyncFinished, ctx: HookContext) -> None:
        ran.append("bad_when")

    @on_sync(name="last", order=4)
    async def last(event: SyncFinished, ctx: HookContext) -> None:
        ran.append(ctx.name)

    def context(spec: HookSpec) -> HookContext:
        return HookContext(spec.name, None, None, None, None, None, None)  # type: ignore[arg-type]

    hooks = HookRunner([boom, slow, bad_when, last], context=context, coalesce=nullcontext)
    hooks.dispatch(_event())
    await hooks.drain()
    assert ran == ["last"]
    assert dict(hooks.failures) == {"boom": 1, "slow": 1, "bad_when": 1}


async def test_a_hook_runs_only_for_its_sources_and_outcomes() -> None:
    ran: list[str] = []

    @on_sync(name="todoist_only", sources=frozenset({"todoist"}))
    async def todoist_only(event: SyncFinished, ctx: HookContext) -> None:
        ran.append("todoist_only")

    @on_sync(name="any_ok")
    async def any_ok(event: SyncFinished, ctx: HookContext) -> None:
        ran.append(event.outcome)

    def context(spec: HookSpec) -> HookContext:
        return HookContext(spec.name, None, None, None, None, None, None)  # type: ignore[arg-type]

    hooks = HookRunner([todoist_only, any_ok], context=context, coalesce=nullcontext)
    hooks.dispatch(_event("failed"))
    hooks.dispatch(_event("ok"))
    await hooks.drain()
    assert ran == ["ok"]


# --- the built-in hooks, end to end through a sync ---------------------------------------------


async def test_a_sync_logs_upstream_changes_for_history_but_not_for_review(
    cache: UnifiedCache,
) -> None:
    source = _Upstream(cache, [_row("1", "Plan trip")])
    svc = _service(cache, source)
    await svc.sync_source("github")
    await svc.drain_hooks()
    item_id = await _id_of(cache, "1")
    (created,) = await cache.list_changes(item_id=item_id)
    assert created["op"] == "sync_create" and created["actor_label"] == "GitHub"
    assert json.loads(created["diff"]) == {"__created__": [None, "Plan trip"]}
    assert actor_kind(created) == "source"

    await svc.sync_source("github")
    await svc.drain_hooks()
    assert len(await cache.list_changes(item_id=item_id)) == 1, "an unchanged sync logs nothing"

    source.rows = [_row("1", "Plan the trip", done=True)]
    await svc.sync_source("github")
    await svc.drain_hooks()
    edited = (await cache.list_changes(item_id=item_id))[0]
    assert edited["op"] == "sync_complete"
    assert json.loads(edited["diff"]) == {
        "title": ["Plan trip", "Plan the trip"],
        "done": [False, True],
    }
    assert await cache.list_changes(pending_review=True) == []


async def test_a_sync_logs_its_changes_with_every_hook_switched_off(cache: UnifiedCache) -> None:
    source = _Upstream(cache, [_row("1", "Plan trip")])
    svc = _service(cache, source, hooks_disabled="assigned_delta,ui_refresh,wikilinks")
    await svc.sync_source("github")
    item_id = await _id_of(cache, "1")
    source.rows = [_row("1", "Plan trip", done=True)]
    await svc.sync_source("github")
    source.rows = [_row("1", "Plan trip")]
    await svc.sync_source("github")
    source.rows = []
    await svc.sync_source("github")
    ops = [c["op"] for c in reversed(await cache.list_changes(item_id=item_id))]
    assert ops == ["sync_create", "sync_complete", "sync_reopen", "sync_delete"]
    deleted = (await cache.list_changes(item_id=item_id))[0]
    assert deleted["diff"] is None and actor_kind(deleted) == "source"


async def test_a_sync_stopped_halfway_logs_exactly_the_items_it_wrote(cache: UnifiedCache) -> None:
    store = cache.get_source_store("github")
    await store.upsert_item(**_row("1", "First"))
    with pytest.raises(RuntimeError):
        async with store.transaction():
            await store.upsert_item(**_row("2", "Second"))
            raise RuntimeError("the provider stopped answering")
    first = await _id_of(cache, "1")
    assert [c["op"] for c in await cache.list_changes(item_id=first)] == ["sync_create"]
    assert await cache.get_item_by_external(source="github", external_id="2") is None
    async with cache.connect() as conn, conn.execute("SELECT COUNT(*) FROM item_changes") as cur:
        assert (await cur.fetchone())[0] == 1


async def test_a_sync_announces_new_assignments_and_refreshes_open_pages_once(
    cache: UnifiedCache,
) -> None:
    source = _Upstream(cache, [_row("7", "Review PR", assigned_to_me=True), _row("8", "Other")])
    svc = _service(cache, source)
    async with svc._events.subscribe() as queue:
        await svc.sync_source("github")
        await svc.drain_hooks()
        published = [queue.get_nowait() for _ in range(queue.qsize())]
    for event in published:
        event.pop("seq", None)
    assert {"type": "assigned_delta", "source": "github", "added": ["7"]} in published
    changed = [e for e in published if e.get("type") == "item_changed"]
    assert len(changed) == 1, "the hooks' live updates reach open pages as one event"


async def test_a_synced_body_gets_its_wikilinks(cache: UnifiedCache) -> None:
    source = _Upstream(cache, [_row("1", "Budget"), _row("2", "Trip", body="See [[Budget]].")])
    svc = _service(cache, source)
    await svc.sync_source("github")
    await svc.drain_hooks()
    links = await svc.list_links(await _id_of(cache, "2"))
    assert [link["item_title"] for link in links["outgoing"]] == ["Budget"]


async def test_a_switched_off_hook_does_not_run(cache: UnifiedCache) -> None:
    source = _Upstream(cache, [_row("1", "Budget"), _row("2", "Trip", body="See [[Budget]].")])
    svc = _service(cache, source, hooks_disabled="wikilinks")
    await svc.sync_source("github")
    await svc.drain_hooks()
    assert (await svc.list_links(await _id_of(cache, "2")))["outgoing"] == []


# --- source connected and disconnected -----------------------------------------------------------


def _changed(connected: bool, source: str = "github") -> SourceChanged:
    return SourceChanged(source, connected, datetime(2026, 1, 1, tzinfo=UTC))


async def test_a_source_hook_runs_only_on_its_own_kind_of_event() -> None:
    ran: list[str] = []

    @on_source(name="on_connect", connected=True)
    async def on_connect(event: SourceChanged, ctx: HookContext) -> None:
        ran.append(f"connect:{event.source}")

    @on_source(name="on_disconnect", connected=False, sources=frozenset({"todoist"}))
    async def on_disconnect(event: SourceChanged, ctx: HookContext) -> None:
        ran.append(f"disconnect:{event.source}")

    @on_sync(name="after_sync")
    async def after_sync(event: SyncFinished, ctx: HookContext) -> None:
        ran.append("sync")

    def context(spec: HookSpec) -> HookContext:
        return HookContext(spec.name, None, None, None, None, None, None)  # type: ignore[arg-type]

    hooks = HookRunner(
        [on_connect, on_disconnect, after_sync], context=context, coalesce=nullcontext
    )
    hooks.dispatch(_changed(True))
    hooks.dispatch(_changed(False))  # github: not one of on_disconnect's sources
    hooks.dispatch(_changed(False, "todoist"))
    hooks.dispatch(_event())
    await hooks.drain()
    assert sorted(ran) == ["connect:github", "disconnect:todoist", "sync"]


async def test_connecting_a_source_asks_the_background_loop_to_sync_it_now(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = _service(cache, _Upstream(cache, []))
    asked: list[str] = []

    class _Loop:
        def sync_soon(self, name: str) -> None:
            asked.append(name)

    monkeypatch.setattr(svc, "_background_sync", _Loop())
    svc.source_changed("github", connected=True)
    svc.source_changed("github", connected=False)
    svc.source_changed("local", connected=True)
    await svc.drain_hooks()
    assert asked == ["github"]


async def test_without_a_background_loop_connecting_asks_for_nothing(cache: UnifiedCache) -> None:
    svc = _service(cache, _Upstream(cache, []))
    svc.source_changed("github", connected=True)
    await svc.drain_hooks()
    assert dict(svc._hooks.failures) == {}


async def test_a_requested_source_syncs_on_the_next_tick_even_when_fresh(
    cache: UnifiedCache,
) -> None:
    from notesmcp.aggregator.background_sync import BackgroundSync

    class _Fresh(_Upstream):
        syncs = 0

        async def sync(self, *, since: Any, identity: Any) -> SyncResult:
            self.syncs += 1
            return await super().sync(since=since, identity=identity)

        def sync_state(self) -> SyncState:
            return replace(super().sync_state(), last_sync_at=datetime.now(UTC))

    source = _Fresh(cache, [_row("1", "Plan trip")])
    svc = _service(cache, source, github_stale_secs=3600)
    loop = BackgroundSync(service=svc)
    await loop._tick()
    assert source.syncs == 0
    loop.sync_soon("github")
    await loop._tick()
    assert source.syncs == 1
    await loop._tick()
    assert source.syncs == 1
    # The sync's hooks run in the background; one still in a cache call when the loop closes
    # kills the cache's thread, and closing that cache then waits forever.
    await svc.drain_hooks()


# --- a body written through this server ----------------------------------------------------------


async def test_a_written_body_has_its_wikilinks_when_the_write_returns(
    cache: UnifiedCache,
) -> None:
    svc = _service(cache, _Upstream(cache, []))
    await svc.add_item(title="Budget")
    note = await svc.add_item(title="Trip", body="See [[Budget]].")
    links = await svc.list_links(str(note.id))
    assert [link["item_title"] for link in links["outgoing"]] == ["Budget"]
    await svc.update_item(note.id, body="Nothing linked now.")
    assert (await svc.list_links(str(note.id)))["outgoing"] == []


async def test_a_failing_body_hook_is_logged_and_the_write_still_returns(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = _service(cache, _Upstream(cache, []))

    async def broken(item_id: str, body: str) -> None:
        raise RuntimeError("index unavailable")

    monkeypatch.setattr(svc._writes, "refresh_wikilinks", broken)
    note = await svc.add_item(title="Trip", body="See [[Budget]].")
    assert (await cache.get_item_row(str(note.id))) is not None
    assert dict(svc._hooks.failures) == {"wikilinks_on_write": 1}


async def test_switching_off_the_write_hook_stops_links_from_edits(cache: UnifiedCache) -> None:
    svc = _service(cache, _Upstream(cache, []), hooks_disabled="wikilinks_on_write")
    await svc.add_item(title="Budget")
    note = await svc.add_item(title="Trip", body="See [[Budget]].")
    assert (await svc.list_links(str(note.id)))["outgoing"] == []
