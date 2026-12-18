"""End-to-end aggregator tests for the extended remote-write surface:
comments, assignees, status, labels.

Asserts the aggregator routes each op to the right provider method, applies
the appropriate local-state side effects, and surfaces ReadOnlyError for
local items and providers that don't implement an op.
"""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ReadOnlyError
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import Comment, HealthCheck, SyncResult, SyncState
from tests.databases import make_cache


class _Source(BaseSource):
    name: str
    is_remote: bool
    identity: str

    def __init__(
        self,
        name: str,
        *,
        is_remote: bool = True,
        identity: str = "",
        supports: set[str] | None = None,
    ) -> None:
        self.name = name
        self.is_remote = is_remote
        self.identity = identity
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._supports = supports

    # Read surface ----------------------------------------------------
    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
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
        return {"backend": self.name, "is_remote": self.is_remote}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)

    # Write surface ---------------------------------------------------
    def _check(self, op: str) -> None:
        if self._supports is not None and op not in self._supports:
            raise NotImplementedError

    async def add_comment(self, *, external_id, external_url, body) -> Comment:  # type: ignore[no-untyped-def]
        self._check("add_comment")
        self.calls.append(("add_comment", {"external_id": external_id, "body": body}))
        return Comment(author="me", body=body, created_at="2026-01-01T00:00:00Z")

    async def set_assignee(self, *, external_id, external_url, assignee) -> None:  # type: ignore[no-untyped-def]
        self._check("set_assignee")
        self.calls.append(("set_assignee", {"external_id": external_id, "assignee": assignee}))

    async def set_remote_status(self, *, external_id, external_url, status) -> None:  # type: ignore[no-untyped-def]
        self._check("set_remote_status")
        self.calls.append(("set_remote_status", {"external_id": external_id, "status": status}))

    async def add_remote_label(self, *, external_id, external_url, label) -> None:  # type: ignore[no-untyped-def]
        self._check("add_remote_label")
        self.calls.append(("add_remote_label", {"external_id": external_id, "label": label}))

    async def remove_remote_label(self, *, external_id, external_url, label) -> None:  # type: ignore[no-untyped-def]
        self._check("remove_remote_label")
        self.calls.append(("remove_remote_label", {"external_id": external_id, "label": label}))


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


async def _seed_remote(cache: UnifiedCache, source: str = "github") -> None:
    await cache.upsert_item(
        id="R1",
        source=source,
        external_id="42",
        external_url=f"https://example.com/{source}/42",
        title="remote item",
        body="",
        is_task=True,
        done=False,
    )


async def _seed_local(cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="L1",
        source="local",
        external_id=None,
        title="local item",
        body="",
        is_task=True,
        done=False,
    )


# --- comments ---------------------------------------------------------


@pytest.mark.asyncio
async def test_add_comment_routes_to_provider(cache: UnifiedCache) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.add_comment("R1", "lgtm")  # type: ignore[arg-type]
    assert gh.calls == [("add_comment", {"external_id": "42", "body": "lgtm"})]


@pytest.mark.asyncio
async def test_add_comment_on_a_local_item_is_kept_here(cache: UnifiedCache) -> None:
    local = _Source("local", is_remote=False)
    svc = _make_svc(cache, {"local": local})
    await _seed_local(cache)
    await svc.add_comment("L1", "lgtm")  # type: ignore[arg-type]
    kept = await cache.list_kept_comments("item", "L1", limit=10)
    assert [c.body for c in kept] == ["lgtm"] and local.calls == []


# --- assignees --------------------------------------------------------


@pytest.mark.asyncio
async def test_set_assignee_records_assigned_to_me_when_match(cache: UnifiedCache) -> None:
    """If the new assignee equals the source's identity, the cache row's
    assigned_to_me flag flips to 1."""
    gh = _Source("github", identity="octocat")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.set_assignee("R1", "octocat")  # type: ignore[arg-type]
    row = await cache.get_item_row("R1")
    assert row is not None and row["assigned_to_me"] == 1
    assert gh.calls == [("set_assignee", {"external_id": "42", "assignee": "octocat"})]


@pytest.mark.asyncio
async def test_set_assignee_matches_identity_ignoring_case(cache: UnifiedCache) -> None:
    """Every source matches identity case-insensitively unless it overrides identity_matches."""
    gh = _Source("github", identity="octocat")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.set_assignee("R1", "OctoCat")  # type: ignore[arg-type]
    row = await cache.get_item_row("R1")
    assert row is not None and row["assigned_to_me"] == 1


@pytest.mark.asyncio
async def test_set_assignee_clears_assigned_to_me_for_other_user(
    cache: UnifiedCache,
) -> None:
    gh = _Source("github", identity="octocat")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.set_assignee("R1", "alice")  # type: ignore[arg-type]
    row = await cache.get_item_row("R1")
    assert row is not None and row["assigned_to_me"] == 0


@pytest.mark.asyncio
async def test_set_assignee_none_clears_assigned_to_me(cache: UnifiedCache) -> None:
    gh = _Source("github", identity="octocat")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.set_assignee("R1", None)  # type: ignore[arg-type]
    row = await cache.get_item_row("R1")
    assert row is not None and row["assigned_to_me"] == 0
    assert gh.calls[-1] == ("set_assignee", {"external_id": "42", "assignee": None})


@pytest.mark.asyncio
async def test_set_assignee_on_a_local_item_keeps_free_text(cache: UnifiedCache) -> None:
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    await _seed_local(cache)
    item = await svc.set_assignee("L1", " Sam ")  # type: ignore[arg-type]
    assert item.assignee == "Sam"
    assert (await svc.set_assignee("L1", None)).assignee is None  # type: ignore[arg-type]


# --- status -----------------------------------------------------------


@pytest.mark.asyncio
async def test_set_remote_status_routes_to_provider(cache: UnifiedCache) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.set_remote_status("R1", "completed")  # type: ignore[arg-type]
    assert gh.calls == [("set_remote_status", {"external_id": "42", "status": "completed"})]


@pytest.mark.asyncio
async def test_set_remote_status_unsupported_provider_raises_read_only(
    cache: UnifiedCache,
) -> None:
    """Source that raises NotImplementedError surfaces as ReadOnlyError."""
    td = _Source("todoist", supports={"add_comment"})
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "todoist": td})
    await _seed_remote(cache, source="todoist")
    with pytest.raises(ReadOnlyError):
        await svc.set_remote_status("R1", "x")  # type: ignore[arg-type]


# --- labels -----------------------------------------------------------


@pytest.mark.asyncio
async def test_add_remote_label_routes_and_mirrors_to_local_tag(cache: UnifiedCache) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.add_remote_label("R1", "bug")  # type: ignore[arg-type]
    assert gh.calls == [("add_remote_label", {"external_id": "42", "label": "bug"})]
    # Mirrored as a local tag — exists in the tags table and linked to R1.
    tag_row = await cache.get_tag_by_name("bug")
    assert tag_row is not None
    linked = await cache.get_item_tag_ids("R1")
    assert str(tag_row["id"]) in linked


@pytest.mark.asyncio
async def test_remove_remote_label_routes_and_drops_local_tag(cache: UnifiedCache) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    # Seed by adding first.
    await svc.add_remote_label("R1", "bug")  # type: ignore[arg-type]
    gh.calls.clear()
    await svc.remove_remote_label("R1", "bug")  # type: ignore[arg-type]
    assert gh.calls == [("remove_remote_label", {"external_id": "42", "label": "bug"})]
    tag_row = await cache.get_tag_by_name("bug")
    assert tag_row is not None
    linked = await cache.get_item_tag_ids("R1")
    assert str(tag_row["id"]) not in linked


@pytest.mark.asyncio
async def test_bulk_tag_writes_a_synced_items_tag_as_its_label(cache: UnifiedCache) -> None:
    gh, local = _Source("github"), _Source("local", is_remote=False)
    svc = _make_svc(cache, {"local": local, "github": gh})
    await _seed_remote(cache)
    await _seed_local(cache)
    out = await svc.bulk_tag(add=("bug",), ids=["R1", "L1"])
    assert out.applied == 2
    assert gh.calls == [("add_remote_label", {"external_id": "42", "label": "bug"})]
    tag_row = await cache.get_tag_by_name("bug")
    assert tag_row is not None
    assert str(tag_row["id"]) in await cache.get_item_tag_ids("L1")
    assert local.calls == []


@pytest.mark.asyncio
async def test_label_local_item_rejected(cache: UnifiedCache) -> None:
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    await _seed_local(cache)
    with pytest.raises(ReadOnlyError):
        await svc.add_remote_label("L1", "x")  # type: ignore[arg-type]
    with pytest.raises(ReadOnlyError):
        await svc.remove_remote_label("L1", "x")  # type: ignore[arg-type]


# --- NotImplementedError → ReadOnlyError translation (symmetry with status) ---


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "op,args",
    [
        ("add_comment", ("body",)),
        ("set_assignee", ("alice",)),
        ("add_remote_label", ("bug",)),
        ("remove_remote_label", ("bug",)),
    ],
)
async def test_unsupported_op_raises_read_only(
    cache: UnifiedCache, op: str, args: tuple[str, ...]
) -> None:
    """A provider whose method raises NotImplementedError surfaces as ReadOnlyError
    on every write op — symmetry with the existing status-op coverage."""
    td = _Source("todoist", supports={"never"})
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "todoist": td})
    await _seed_remote(cache, source="todoist")
    with pytest.raises(ReadOnlyError):
        await getattr(svc, op)("R1", *args)  # type: ignore[arg-type]


# --- set_remote_status schedules an on-access sync after remote write ---


@pytest.mark.asyncio
async def test_set_remote_status_schedules_on_access_sync(cache: UnifiedCache) -> None:
    """After a remote-status write, the service kicks an on-access sync so the
    cache's derived done/open state catches up without the caller having to
    remember to call sync_source. Asserts a task lands in _on_access_tasks."""
    import asyncio

    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.set_remote_status("R1", "completed")  # type: ignore[arg-type]
    # Exactly one task should be scheduled (the on-access sync).
    assert len(svc._sync._on_access_tasks) == 1
    # Drain to avoid leaking the task across tests.
    pending = list(svc._sync._on_access_tasks)
    await asyncio.gather(*pending, return_exceptions=True)


# --- tag_mirror_drift logs + re-raises on cache failure after remote success ---


@pytest.mark.asyncio
async def test_tag_mirror_drift_logged_and_raised(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the local mirror fails after a successful remote write, the
    divergence must be logged at ERROR and the exception must propagate so the
    operator sees the failure (next sync heals state)."""
    import logging

    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)

    async def _boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("cache write failed")

    # Force the local mirror step to fail AFTER the remote write succeeds.
    monkeypatch.setattr(cache, "add_item_tag", _boom)

    with (
        caplog.at_level(logging.ERROR, logger="notesmcp.aggregator.service"),
        pytest.raises(RuntimeError, match="cache write failed"),
    ):
        await svc.add_remote_label("R1", "bug")  # type: ignore[arg-type]
    # Remote write must have happened.
    assert gh.calls == [("add_remote_label", {"external_id": "42", "label": "bug"})]
    # Drift must have been logged (structured event name).
    assert any("tag_mirror_drift" in rec.message for rec in caplog.records), caplog.records


@pytest.mark.asyncio
async def test_a_retried_comment_with_the_same_key_posts_once(cache: UnifiedCache) -> None:
    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    first = await svc.add_comment("R1", "lgtm", idempotency_key="c1")  # type: ignore[arg-type]
    again = await svc.add_comment("R1", "lgtm", idempotency_key="c1")  # type: ignore[arg-type]
    assert len(gh.calls) == 1
    # The retry answers the comment the provider created, not a guess.
    assert again == first == Comment(author="me", body="lgtm", created_at="2026-01-01T00:00:00Z")


@pytest.mark.asyncio
async def test_a_retried_comment_is_one_history_line(cache: UnifiedCache) -> None:
    # The phone's outbox retries with the same key; History must show one comment, not two.
    svc = _make_svc(
        cache, {"local": _Source("local", is_remote=False), "github": _Source("github")}
    )
    await _seed_remote(cache)
    await svc.add_comment("R1", "lgtm", idempotency_key="c1")  # type: ignore[arg-type]
    await svc.add_comment("R1", "lgtm", idempotency_key="c1")  # type: ignore[arg-type]
    history = await cache.list_changes(item_id="R1")
    assert [row["op"] for row in history].count("add_comment") == 1, history
    # The replay leaves nothing behind: the next comment is logged as usual.
    await svc.add_comment("R1", "ship it")  # type: ignore[arg-type]
    history = await cache.list_changes(item_id="R1")
    assert [row["op"] for row in history].count("add_comment") == 2, history


@pytest.mark.asyncio
async def test_a_comment_key_reused_with_another_body_is_refused(cache: UnifiedCache) -> None:
    from notesmcp.core.errors import ConflictError

    gh = _Source("github")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.add_comment("R1", "lgtm", idempotency_key="c1")  # type: ignore[arg-type]
    with pytest.raises(ConflictError):
        await svc.add_comment("R1", "nope", idempotency_key="c1")  # type: ignore[arg-type]
    await svc.add_comment("R1", "lgtm", idempotency_key="c2")  # type: ignore[arg-type]
    assert len(gh.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("set_remote_status", ("closed",)),
        ("add_remote_label", ("bug",)),
        ("remove_remote_label", ("bug",)),
    ],
)
async def test_a_provider_tool_on_a_local_item_says_it_is_local(
    cache: UnifiedCache, op: str, args: tuple[str, ...]
) -> None:
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    await _seed_local(cache)
    with pytest.raises(ReadOnlyError) as ctx:
        await getattr(svc, op)("L1", *args)
    assert "local item" in str(ctx.value) and "remote items are read-only" not in str(ctx.value)
    assert ctx.value.source == "local"


@pytest.mark.asyncio
async def test_a_remote_item_without_a_provider_says_the_provider_is_not_connected(
    cache: UnifiedCache,
) -> None:
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False)})
    await _seed_remote(cache)
    with pytest.raises(ReadOnlyError) as ctx:
        await svc.add_comment("R1", "hi")  # type: ignore[arg-type]
    assert str(ctx.value) == "GitHub is not connected, so its items cannot be changed."


@pytest.mark.asyncio
async def test_a_provider_assignee_shows_in_the_answer_and_the_next_read(
    cache: UnifiedCache,
) -> None:
    """The edit's answer and later reads show what was set, as labels do (A-B12)."""
    gh = _Source("github", identity="octocat")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    answer = await svc.set_assignee("R1", "  alice ")  # type: ignore[arg-type]
    assert answer.assignee == "alice"
    assert (await svc.get_item("R1")).item.assignee == "alice"  # type: ignore[arg-type]
    assert (await svc.set_assignee("R1", None)).assignee is None  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_next_sync_of_the_item_puts_upstreams_assignee_back_in_charge(
    cache: UnifiedCache,
) -> None:
    """What this server set stands in only until the source reports the item again."""
    from notesmcp.cache._provider_store import SourceStore

    gh = _Source("github", identity="octocat")
    svc = _make_svc(cache, {"local": _Source("local", is_remote=False), "github": gh})
    await _seed_remote(cache)
    await svc.set_assignee("R1", "alice")  # type: ignore[arg-type]
    payload = '{"assignee": {"displayName": "bob", "uniqueName": "bob"}}'
    await SourceStore(cache, "github").upsert_item(
        id="R1",
        external_id="42",
        external_url="https://example.com/github/42",
        title="remote item",
        body="",
        is_task=True,
        done=False,
        raw_payload=payload,
    )
    assert (await svc.get_item("R1")).item.assignee == "bob"  # type: ignore[arg-type]
