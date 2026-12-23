"""End-to-end aggregator tests for remote write-through.

Verifies that AggregatorService routes mark_done / mark_undone / set_body /
set_due on remote items through the source provider and only updates the
local cache once the provider confirms. Provider failures must NOT touch
the cache.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, NotConfiguredError, ReadOnlyError, ValidationError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import Comment, HealthCheck, SyncResult, SyncState
from tests.databases import make_cache


class _NoopSource(BaseSource):
    """Test double matching the read surface of SourceProvider."""

    name: str
    is_remote: bool
    identity = ""

    def __init__(self, name: str, *, is_remote: bool = True) -> None:
        self.name = name
        self.is_remote = is_remote

    async def sync(self, *, since, identity):
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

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
        return {"backend": self.name, "identity": {}, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


class _WritableSource(_NoopSource):
    """Source that records write calls and fails on demand."""

    def __init__(self, name: str, *, fail: bool = False) -> None:
        super().__init__(name)
        self._fail = fail
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def mark_done(self, *, external_id, external_url) -> None:
        self.calls.append(("mark_done", {"external_id": external_id}))
        if self._fail:
            raise AdapterError(backend=self.name, message="remote rejected")

    async def mark_undone(self, *, external_id, external_url) -> None:
        self.calls.append(("mark_undone", {"external_id": external_id}))

    async def set_body(self, *, external_id, external_url, body) -> None:
        self.calls.append(("set_body", {"external_id": external_id, "body": body}))

    async def set_due(self, *, external_id, external_url, due_at) -> None:
        self.calls.append(("set_due", {"external_id": external_id, "due_at": due_at}))


class _ReadOnlySource(_NoopSource):
    """Source that supports nothing — every write attribute is absent."""


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_svc(cache: UnifiedCache, sources: dict[str, object]) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources=sources,  # type: ignore[arg-type]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


@pytest.mark.asyncio
async def test_mark_done_local_item_stays_on_local_path(cache: UnifiedCache) -> None:
    gh = _WritableSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="local task",
        body="",
        is_task=True,
        done=False,
    )
    item = await svc.mark_done("L1")  # type: ignore[arg-type]
    assert item.done is True
    assert gh.calls == []


@pytest.mark.asyncio
async def test_mark_done_remote_routes_to_provider_then_updates_cache(
    cache: UnifiedCache,
) -> None:
    gh = _WritableSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R1",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    item = await svc.mark_done("R1")  # type: ignore[arg-type]
    assert item.done is True
    assert gh.calls == [("mark_done", {"external_id": "42"})]
    row = await cache.get_item_row("R1")
    assert row is not None
    assert row["done"] == 1
    # Cache row must keep its remote provenance — not get rewritten as local.
    assert row["source"] == "github"
    assert row["external_id"] == "42"


@pytest.mark.asyncio
async def test_remote_failure_does_not_update_cache(cache: UnifiedCache) -> None:
    gh = _WritableSource("github", fail=True)
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R1",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    with pytest.raises(AdapterError):
        await svc.mark_done("R1")  # type: ignore[arg-type]
    row = await cache.get_item_row("R1")
    assert row is not None
    assert row["done"] == 0


@pytest.mark.asyncio
async def test_unsupported_operation_raises_read_only(cache: UnifiedCache) -> None:
    ro = _ReadOnlySource("blob")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "blob": ro})
    await cache.upsert_item(
        id="B1",
        source="blob",
        external_id="abc",
        title="blob row",
        body="",
        is_task=True,
        done=False,
    )
    with pytest.raises(ReadOnlyError) as ei:
        await svc.mark_done("B1")  # type: ignore[arg-type]
    assert ei.value.source == "blob"


@pytest.mark.asyncio
async def test_archive_item_on_remote_still_read_only(cache: UnifiedCache) -> None:
    """archive_item is intentionally NOT in the write-through matrix."""
    gh = _WritableSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R2",
        source="github",
        external_id="7",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    with pytest.raises(ReadOnlyError):
        await svc.archive_item("R2")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_unconfigured_source_raises_not_configured(cache: UnifiedCache) -> None:
    schema = CredentialSchema(source="github", title="GitHub", fields=())
    stub = UnconfiguredSource(name="github", schema=schema)
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": stub})
    await cache.upsert_item(
        id="R3",
        source="github",
        external_id="9",
        external_url="https://github.com/owner/repo/issues/9",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    with pytest.raises(NotConfiguredError) as ei:
        await svc.mark_done("R3")  # type: ignore[arg-type]
    assert ei.value.source == "github"


@pytest.mark.asyncio
async def test_set_body_remote_routes_to_provider(cache: UnifiedCache) -> None:
    gh = _WritableSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R4",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="original",
        is_task=True,
        done=False,
    )
    item = await svc.set_body("R4", "updated body")  # type: ignore[arg-type]
    assert item.body == "updated body"
    assert gh.calls == [("set_body", {"external_id": "42", "body": "updated body"})]


@pytest.mark.asyncio
async def test_set_due_remote_routes_to_provider(cache: UnifiedCache) -> None:
    gh = _WritableSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    when = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    await cache.upsert_item(
        id="R5",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )
    await svc.set_due("R5", when)  # type: ignore[arg-type]
    assert gh.calls == [("set_due", {"external_id": "42", "due_at": when})]


@pytest.mark.asyncio
async def test_mark_done_non_task_still_validates(cache: UnifiedCache) -> None:
    """The is_task validation gate fires before the remote call."""
    gh = _WritableSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R6",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh note",
        body="",
        is_task=False,
        done=False,
    )
    with pytest.raises(ValidationError):
        await svc.mark_done("R6")  # type: ignore[arg-type]
    assert gh.calls == []


@pytest.mark.asyncio
async def test_mark_undone_remote_routes_to_provider(cache: UnifiedCache) -> None:
    gh = _WritableSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R7",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh done",
        body="",
        is_task=True,
        done=True,
    )
    item = await svc.mark_undone("R7")  # type: ignore[arg-type]
    assert item.done is False
    assert gh.calls == [("mark_undone", {"external_id": "42"})]


class _SlowSyncSource(_WritableSource):
    """Source whose sync() blocks until released, then writes what it read through its store.

    The test drives the race: starts a sync that has read a stale upstream snapshot (done=False)
    and is paused mid-flight, then calls mark_done. The final cache row must reflect the user's
    write rather than the stale upstream snapshot.
    """

    def __init__(self, name: str, cache: UnifiedCache, item_id: str) -> None:
        super().__init__(name)
        self._cache = cache
        self._item_id = item_id
        self._enter = asyncio.Event()
        self._release = asyncio.Event()
        self.sync_calls = 0

    async def sync(self, *, since, identity):
        self.sync_calls += 1
        # Signal the test that we've entered the sync window.
        self._enter.set()
        # Hold here until the test releases — simulates an in-flight upstream
        # fetch. When released, write the stale (done=False) snapshot to the
        # cache, mirroring what a real sync would do.
        await self._release.wait()
        await self._cache.get_source_store(self.name).upsert_item(
            id=self._item_id,
            external_id="42",
            external_url="https://github.com/owner/repo/issues/42",
            title="gh issue",
            body="",
            is_task=True,
            done=False,
        )
        return SyncResult(items_upserted=1, items_deleted=0, duration_ms=0, outcome="ok")


@pytest.mark.asyncio
async def test_concurrent_sync_does_not_clobber_remote_write(cache: UnifiedCache) -> None:
    """A background sync racing a write-through must not overwrite the new row.

    A sync that read upstream BEFORE the write-through used to be able to finish AFTER it and
    reset done back to False. The write no longer waits for the sync; the run leaves the item
    it wrote alone instead.
    """
    gh = _SlowSyncSource("github", cache, item_id="R_RACE")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R_RACE",
        source="github",
        external_id="42",
        external_url="https://github.com/owner/repo/issues/42",
        title="gh issue",
        body="",
        is_task=True,
        done=False,
    )

    # Start the sync; it will block inside sync() awaiting _release.
    sync_task = asyncio.create_task(svc.sync_source("github"))
    await gh._enter.wait()

    # mark_done finishes while the sync is still in flight.
    item = await asyncio.wait_for(svc.mark_done("R_RACE"), timeout=2)  # type: ignore[arg-type]
    assert item.done is True

    # Release the sync; the stale done=False it read is not applied to the item.
    gh._release.set()
    await sync_task

    # Final cache state reflects the user's write, not the stale sync snapshot.
    row = await cache.get_item_row("R_RACE")
    assert row is not None
    assert row["done"] == 1
    assert gh.calls == [("mark_done", {"external_id": "42"})]


# Silence asyncio's "coroutine never awaited" warnings on the helper class above.
_ = asyncio  # keep import for type hints; tests use the asyncio plugin


class _CommentingSource(_WritableSource):
    async def add_comment(self, *, external_id, external_url, body) -> Comment:
        self.calls.append(("add_comment", {"external_id": external_id}))
        return Comment(author="me", body=body, created_at="2026-01-01T00:00:00Z")

    async def set_remote_status(self, *, external_id, external_url, status) -> None:
        self.calls.append(("set_remote_status", {"external_id": external_id}))


@pytest.mark.parametrize(
    ("op", "args"), [("add_comment", ("Looks good",)), ("set_remote_status", ("closed",))]
)
async def test_a_remote_only_write_tells_live_clients(
    cache: UnifiedCache, op: str, args: tuple[str, ...]
) -> None:
    gh = _CommentingSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R1", source="github", external_id="42", title="gh issue", body="", is_task=True
    )
    async with svc.subscribe_events() as queue:
        await getattr(svc, op)("R1", *args)
        events = [queue.get_nowait() for _ in range(queue.qsize())]
    assert gh.calls[0][0] == op
    announced = [(e["type"], e.get("item_id"), e.get("op")) for e in events]
    assert ("item_changed", "R1", op) in announced


@pytest.mark.parametrize("body", ["", "   \n\t"])
async def test_a_blank_comment_is_refused_before_the_provider_is_called(
    cache: UnifiedCache, body: str
) -> None:
    gh = _CommentingSource("github")
    svc = _make_svc(cache, {"local": _NoopSource("local", is_remote=False), "github": gh})
    await cache.upsert_item(
        id="R1", source="github", external_id="42", title="gh issue", body="", is_task=True
    )
    with pytest.raises(ValidationError, match="body: must not be empty"):
        await svc.add_comment("R1", body)
    assert gh.calls == []


async def test_a_server_handing_over_never_sends_a_write_to_the_provider(
    postgres_container: object,
) -> None:
    """The provider must not change and then the database refuse to record it."""
    from notesmcp.core.errors import DatabaseBusyError
    from notesmcp.storage.postgres.driver import PostgresDatabase
    from notesmcp.storage.url import parse_database_url
    from tests.databases import fresh_postgres_dsn

    dsn = await fresh_postgres_dsn(postgres_container)
    old = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
    await old.open()
    replacement = PostgresDatabase(dsn, handoff_wait_s=20)
    try:
        await old.migrate()
        gh = _WritableSource("github")
        svc = _make_svc(old, {"local": _NoopSource("local", is_remote=False), "github": gh})
        await old.upsert_item(
            id="R1", source="github", external_id="42",
            external_url="https://github.com/owner/repo/issues/42",
            title="gh issue", body="", is_task=True, done=False,
        )  # fmt: skip
        await asyncio.wait_for(replacement.open(), 20)
        with pytest.raises(DatabaseBusyError, match="handing over"):
            await svc.mark_done("R1")  # type: ignore[arg-type]
        assert gh.calls == []
    finally:
        await replacement.close()
        await old.close()


async def test_a_provider_write_running_when_the_handoff_starts_is_recorded(
    postgres_container: object,
) -> None:
    """The old server waits for it: the source changed, so the cache must say so too."""
    from notesmcp.storage.postgres.driver import PostgresDatabase
    from notesmcp.storage.url import parse_database_url
    from tests.databases import fresh_postgres_dsn

    class _SlowSource(_WritableSource):
        def __init__(self) -> None:
            super().__init__("github")
            self.called = asyncio.Event()
            self.release = asyncio.Event()

        async def mark_done(self, *, external_id, external_url) -> None:
            self.called.set()
            await self.release.wait()
            await super().mark_done(external_id=external_id, external_url=external_url)

    dsn = await fresh_postgres_dsn(postgres_container)
    old = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
    await old.open()
    replacement = PostgresDatabase(dsn, handoff_wait_s=20)
    try:
        await old.migrate()
        gh = _SlowSource()
        svc = _make_svc(old, {"local": _NoopSource("local", is_remote=False), "github": gh})
        await old.upsert_item(
            id="R1", source="github", external_id="42",
            external_url="https://github.com/owner/repo/issues/42",
            title="gh issue", body="", is_task=True, done=False,
        )  # fmt: skip
        writing = asyncio.create_task(svc.mark_done("R1"))  # type: ignore[arg-type]
        await asyncio.wait_for(gh.called.wait(), 10)
        opening = asyncio.create_task(replacement.open())

        async def draining() -> None:
            while not old._db._stepping_down:  # type: ignore[attr-defined]
                await asyncio.sleep(0.05)

        await asyncio.wait_for(draining(), 10)
        assert not opening.done(), "the handover waits for the provider write"
        gh.release.set()
        item = await asyncio.wait_for(writing, 20)
        assert item.done is True
        await asyncio.wait_for(opening, 20)
        row = await old.get_item_row("R1")
        assert row is not None and row["done"] == 1
    finally:
        await replacement.close()
        await old.close()


async def test_while_handing_over_reads_answer_and_new_writes_are_refused(
    postgres_container: object,
) -> None:
    """A bulk run's read after a write is not a write; item and record writes wait their turn."""
    import contextvars

    from notesmcp.core.errors import DatabaseBusyError
    from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
    from notesmcp.services import record_types, records
    from notesmcp.storage.postgres.driver import PostgresDatabase
    from notesmcp.storage.url import parse_database_url
    from tests.databases import fresh_postgres_dsn

    dsn = await fresh_postgres_dsn(postgres_container)
    old = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
    await old.open()
    replacement = PostgresDatabase(dsn, handoff_wait_s=20)
    release = asyncio.Event()
    try:
        await old.migrate()
        svc = _make_svc(old, {"local": _NoopSource("local", is_remote=False)})
        project = str((await svc.create_project("Sales")).id)
        company = RecordTypeDef(
            name="Company", purpose="", fields=(FieldDef("name", FieldKind.TEXT),)
        )
        await record_types.define_type(svc, project, company, author="t")
        task = await svc.add_item(title="pay rent", is_task=True)

        async def running_write() -> None:
            async with old.claim_write():
                await release.wait()

        fresh = contextvars.Context
        holding = asyncio.create_task(running_write(), context=fresh())
        opening = asyncio.create_task(replacement.open())

        async def draining() -> None:
            while not old._db._stepping_down:  # type: ignore[attr-defined]
                await asyncio.sleep(0.05)

        await asyncio.wait_for(draining(), 10)
        due = svc._writes.next_copy_due(task.id)  # what a bulk complete reads after each write
        assert await asyncio.create_task(due, context=fresh()) is None
        with pytest.raises(DatabaseBusyError, match="handing over"):
            await asyncio.create_task(svc.mark_done(task.id), context=fresh())
        with pytest.raises(DatabaseBusyError, match="handing over"):
            await asyncio.create_task(
                records.write_record(svc, project, "Company", {"name": "Acme"}, author="t"),
                context=fresh(),
            )
        release.set()
        await asyncio.wait_for(holding, 10)
        await asyncio.wait_for(opening, 20)
    finally:
        release.set()
        await replacement.close()
        await old.close()


async def test_a_write_authenticated_before_a_failback_waits_for_a_fresh_key_check(
    postgres_container: object,
) -> None:
    """The key may have been revoked or narrowed at the other server meanwhile."""
    from notesmcp.core.errors import DatabaseBusyError
    from notesmcp.security import api_keys as ak
    from notesmcp.storage.url import parse_database_url
    from tests.databases import fresh_postgres_dsn

    dsn = await fresh_postgres_dsn(postgres_container)
    old = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
    await old.open()
    try:
        await old.migrate()
        svc = _make_svc(old, {"local": _NoopSource("local", is_remote=False)})
        minted = await ak.mint(old, label="x", scope="write")
        # This task is one slow request: its key is checked now, its write comes later.
        assert await ak.verify(old, token=minted.token) is not None
        new = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
        await asyncio.wait_for(new.open(), 20)
        await new.close()

        async def taken_back() -> None:
            while not old.claim_background_work():
                await asyncio.sleep(0.05)

        await asyncio.wait_for(taken_back(), 15)
        with pytest.raises(DatabaseBusyError, match="changed hands"):
            await svc.add_item(title="authenticated before the failback")
        assert await ak.verify(old, token=minted.token) is not None  # the retry checks again
        await svc.add_item(title="checked again")
    finally:
        await old.close()
