"""What every item write builds on: row writers, read-back, idempotent replay and remote calls."""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._idempotency import (
    _fingerprint,
    validate_idempotency_key,
)
from notesmcp.aggregator._row import (
    iso_to_dt,
    replace_tag_ids,
    row_to_item,
    row_to_tag,
)
from notesmcp.aggregator.agent_rules import guard
from notesmcp.aggregator.locks import KeyedLocks, LockRegistry
from notesmcp.core.clock import Clock
from notesmcp.core.errors import (
    AdapterError,
    ConflictError,
    NotFoundError,
    ReadOnlyError,
    ValidationError,
)
from notesmcp.core.ids import (
    ItemId,
    TagId,
    new_tag_id,
)
from notesmcp.core.mentions import find_mentions
from notesmcp.core.models import (
    LOCAL_SOURCE,
    Item,
    Tag,
    is_local,
)
from notesmcp.hooks.contract import BodyChanged
from notesmcp.providers.contract import SourceProvider, people_capable
from notesmcp.registry import lookup as registry
from notesmcp.registry.spec import REMOTE_WRITES, VERB_CAPABILITY
from notesmcp.security.scope import require_project

if TYPE_CHECKING:
    from notesmcp.aggregator.people import PeopleCollaborator
    from notesmcp.aggregator.sync import SyncCollaborator
    from notesmcp.cache import IdempotencyRecord, StoredPerson
from notesmcp.aggregator.write_gate import WriteGate

logger = logging.getLogger(__name__)


# The operations a provider may implement for a remote write; a name outside this set is a typo.
REMOTE_OPS = frozenset(REMOTE_WRITES)


def _provider_title(source_name: str) -> str:
    return registry.title_of(source_name)


def _declares(source_name: str, op: str) -> bool:
    """True when the provider registered as ``source_name`` declares the capability for ``op``."""
    return registry.has_capability(source_name, VERB_CAPABILITY[op])


def _cannot(source_name: str, item_id: str, op: str) -> ReadOnlyError:
    action = REMOTE_WRITES[op].action
    return ReadOnlyError(
        source=source_name,
        item_id=item_id,
        message=f"{_provider_title(source_name)} cannot {action}.",
    )


def _local_only(source_name: str, item_id: str) -> ReadOnlyError:
    return ReadOnlyError(
        source=source_name,
        item_id=item_id,
        message=f"Only local items can be changed this way; this one comes from "
        f"{_provider_title(source_name)}.",
    )


def _writable_provider_titles() -> str:
    """Titles of the providers that declare at least one remote write, in registration order."""
    writes = {VERB_CAPABILITY[op] for op in REMOTE_OPS}
    return ", ".join(spec.title for spec in registry.specs() if spec.capabilities & writes)


class WriteBase(WriteGate):
    """Helpers the write mixins share; ``WritesCollaborator`` sets the attributes."""

    _sources: dict[str, SourceProvider]
    _clock: Clock
    _zone: tzinfo
    _locks: LockRegistry
    _sync: SyncCollaborator
    _people: PeopleCollaborator
    _idempotency_ttl: timedelta
    _project_names: asyncio.Lock
    # One lock per idempotency key: a repeat of a key waits for the first run; other keys run
    # side by side (a keyed bulk run may make 50 s of provider calls).
    _keyed_runs: KeyedLocks
    _review_lock: asyncio.Lock
    # The body-changed hooks (wikilinks among them), run before the write returns.
    _body_hooks: Callable[[BodyChanged], Awaitable[None]]

    async def _match_person(self, item_id: str, name: str) -> StoredPerson | None:
        """The person of the item's project with id ``name`` (any case), else with that detail.

        The detail (an email or login) is what some sources keep as an item's assignee, so an
        ``assignee_id`` read back from an item names its person too.
        """
        people = (await self._people.people_for_item(item_id)).people
        folded = name.casefold()
        return (
            next((p for p in people if p.person_id == name), None)
            or next((p for p in people if p.person_id.casefold() == folded), None)
            or next((p for p in people if (p.detail or "").casefold() == folded), None)
        )

    async def _check_mentions(
        self, row: dict[str, Any], text: str, field: str, *, kept: str = ""
    ) -> None:
        """Refuse a new mention of someone the synced item's project does not list, before writing.

        A local item may mention any name; a source that lists no people is not checked. A
        mention already in ``kept`` (the stored body) stays allowed: synced text can name
        people the list lacks, and editing around them must keep working.
        """
        source = str(row["source"])
        project_id = row.get("project_id")
        known = {m.person_id for m in find_mentions(kept)}
        mentions = [m for m in find_mentions(text) if m.person_id not in known]
        if not mentions or not project_id or not people_capable(self._sources.get(source), source):
            return
        item_id = str(row["id"])
        refreshed = False
        for mention in mentions:
            if await self._match_person(item_id, mention.person_id) is not None:
                continue
            if not refreshed:
                await self._people.refresh_project(str(project_id))
                refreshed = True
                if await self._match_person(item_id, mention.person_id) is not None:
                    continue
            raise ValidationError(
                field=field,
                reason=(
                    f"@{mention.name} is not one of this project's people; list them with "
                    f"GET /projects/{project_id}/people."
                ),
            )

    async def _body_changed(self, item_id: str, body: str, *, op: str, source: str) -> None:
        """Run the body hooks once the write is stored: after the open transaction commits, or
        now when none is open. Still before the write returns, but never holding the database
        writer (wikilinks parses Markdown for up to 30 s); the runner logs a failure, never
        raises it, so a committed write is never reported as failed."""
        event = BodyChanged(item_id, source, op, body, self._clock())
        await self._cache.defer_until_commit(functools.partial(self._body_hooks, event))

    async def _write_local_row(self, merged: dict[str, Any]) -> None:
        """Persist an existing local row using the merged dict."""
        await self._write_cache_row({**merged, "source": LOCAL_SOURCE, "external_id": None})

    async def _write_cache_row(self, merged: dict[str, Any]) -> None:
        """Persist an existing row preserving its source / external_id.

        Used by the state-mutation paths (`mark_done`, `set_body`, etc.) after
        a remote write succeeds — the local cache mirrors the new value but the
        row keeps its remote provenance.
        """
        await self._cache.upsert_item(
            id=str(merged["id"]),
            source=str(merged["source"]),
            external_id=(str(merged["external_id"]) if merged.get("external_id") else None),
            external_url=(str(merged["external_url"]) if merged.get("external_url") else None),
            title=str(merged["title"]),
            body=str(merged["body"]) if merged.get("body") is not None else "",
            is_task=bool(merged.get("is_task", False)),
            done=bool(merged.get("done", False)),
            done_at=iso_to_dt(merged.get("done_at")),
            due_at=iso_to_dt(merged.get("due_at")),
            snoozed_until=iso_to_dt(merged.get("snoozed_until")),
            project_id=(str(merged["project_id"]) if merged.get("project_id") else None),
            assigned_to_me=bool(merged.get("assigned_to_me", False)),
            archived=bool(merged.get("archived", False)),
            created_at=iso_to_dt(merged.get("created_at")),
            updated_at=iso_to_dt(merged.get("updated_at")),
            raw_payload=(str(merged["raw_payload"]) if merged.get("raw_payload") else None),
        )

    @asynccontextmanager
    async def _healing_drift(
        self, op: str, source: str, item_id: str, **context: str
    ) -> AsyncIterator[None]:
        """After a remote write succeeded: a failing cache mirror is logged, synced, re-raised."""
        try:
            yield
        except Exception:
            logger.exception(
                "tag_mirror_drift",
                extra={
                    "op": op,
                    "source": source,
                    "item_id": item_id,
                    **context,
                    "hint": "remote write succeeded; cache mirror failed - a sync will heal it",
                },
            )
            self._sync.spawn_on_access_sync(source)
            raise

    async def run_once(
        self,
        kind: str,
        idempotency_key: str | None,
        fields: dict[str, Any],
        create: Callable[[], Awaitable[tuple[str, str]]],
    ) -> str:
        """Run ``create`` once per key: a repeat with the same ``fields`` gets the first answer.

        ``create`` returns ``(target_id, response_json)``; this returns the response JSON. A
        reuse of the key with other ``fields`` is a 409. Without a key, ``create`` just runs.
        """
        if idempotency_key is None:
            return (await create())[1]
        key = validate_idempotency_key(idempotency_key)
        request_hash = _fingerprint(fields)
        async with self._keyed_runs.holding(f"{kind}:{key}"):
            record = await self._replayed_record(kind, key, request_hash)
            if record is not None and record.response is not None:
                return record.response
            # One transaction: a crash never keeps the created row without its key.
            async with self._cache.transaction():
                target_id, response = await create()
                await self._cache.record_idempotency_key(
                    kind=kind,
                    key=key,
                    target_id=target_id,
                    request_hash=request_hash,
                    now=self._clock(),
                    live_after=self._clock() - self._idempotency_ttl,
                    response=response,
                )
            return response

    async def run_once_at_least(
        self,
        kind: str,
        idempotency_key: str | None,
        fields: dict[str, Any],
        run: Callable[[], Awaitable[tuple[str, str]]],
    ) -> str:
        """``run_once`` for work that cannot share one transaction, such as calls to providers.

        At least once: a crash between the work and saving the key lets a retry run it again, so
        it suits work that ends the same when run twice (setting a value, not adding one).
        """
        if idempotency_key is None:
            return (await run())[1]
        key = validate_idempotency_key(idempotency_key)
        request_hash = _fingerprint(fields)
        async with self._keyed_runs.holding(f"{kind}:{key}"):
            record = await self._replayed_record(kind, key, request_hash)
            if record is not None and record.response is not None:
                return record.response
            target_id, response = await run()
            await self._remember_key(kind, key, target_id, request_hash, response=response)
            return response

    async def _replayed_target(self, kind: str, key: str, request_hash: str) -> str | None:
        """Id a live earlier create with this key made; a reuse with other input is refused."""
        record = await self._replayed_record(kind, key, request_hash)
        return record.target_id if record is not None else None

    async def _replayed_record(
        self, kind: str, key: str, request_hash: str
    ) -> IdempotencyRecord | None:
        record = await self._cache.get_idempotency_record(
            kind=kind, key=key, not_before=self._clock() - self._idempotency_ttl
        )
        if record is None:
            return None
        if record.request_hash is not None and record.request_hash != request_hash:
            raise ConflictError(
                f"idempotency_key {key!r} was already used for a different {kind} request; "
                f"send a new key to create another {kind}"
            )
        return record

    async def _remember_key(
        self,
        kind: str,
        key: str,
        target_id: str,
        request_hash: str,
        *,
        response: str | None = None,
    ) -> None:
        now = self._clock()
        await self._cache.record_idempotency_key(
            kind=kind,
            key=key,
            target_id=target_id,
            request_hash=request_hash,
            now=now,
            live_after=now - self._idempotency_ttl,
            response=response,
        )

    async def _require_local(self, item_id: str) -> dict[str, Any]:
        row = await self._require_item(item_id)
        if not is_local(str(row["source"])):
            raise _local_only(str(row["source"]), item_id)
        return row

    async def _require_local_project(self, project_id: str) -> dict[str, Any]:
        missing = f"project not found: {project_id}"
        row = await self._cache.get_project_row(project_id)
        if row is None:
            raise NotFoundError(missing)
        require_project(project_id, "write", missing=missing)
        if not is_local(str(row["source"])):
            raise ReadOnlyError(source=str(row["source"]), item_id=project_id)
        return row

    async def _guard_row(self, row: dict[str, Any], op: str) -> None:
        """Apply the owner's agent rules to a write on ``row``."""
        await guard(
            self._cache,
            op,
            item_id=str(row["id"]),
            synced=not is_local(str(row["source"])),
            is_note=not row["is_task"],
        )

    @staticmethod
    def _require_provider_item(row: dict[str, Any], op: str) -> None:
        """Provider-only writes (comments, status, labels, assignee) refuse a local item."""
        if is_local(str(row["source"])):
            raise ReadOnlyError(
                source=str(row["source"]),
                item_id=str(row["id"]),
                message=(
                    f"{op} works on items synced from a provider ({_writable_provider_titles()}); "
                    f"item {row['id']} is a local item. Use update_item for local fields and tags."
                ),
            )

    async def _read_back(self, item_id: str, when: str) -> dict[str, Any]:
        """The row just written, or an ``AdapterError`` naming ``when`` if it is gone."""
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise AdapterError(backend=LOCAL_SOURCE, message=f"item {item_id} vanished {when}")
        return row

    async def _remote_write(self, row: dict[str, Any], op: str, **kwargs: Any) -> Any:
        """Route a write to the source provider and return what it answers (``add_comment``: the
        created comment); surface NotConfigured / unsupported.

        - A provider whose registry spec does not declare the capability for ``op`` →
          ReadOnlyError naming the provider and the action; the source is not called.
        - A server handing its Postgres database over → `DatabaseBusyError`; the source is
          not called.
        - `NotConfiguredError` (stub source) propagates as-is so MCP / web map it
          to the existing `source_not_configured` error code.
        - `NotImplementedError` from the provider → the same ReadOnlyError (provider
          doesn't support this operation on this item type).
        - Missing remote provenance on the cache row (`external_id`) → AdapterError;
          providers raise the same for a missing `external_url`, so both
          cache-corruption symptoms surface uniformly.
        """
        if op not in REMOTE_OPS:
            raise ValueError(f"unknown remote write op: {op!r}")
        # Before the provider is called: a server handing over must not change the source and
        # then fail to record it.
        self._cache.ensure_accepts_writes()
        source_name = str(row["source"])
        item_id = str(row["id"])
        source = self._sources.get(source_name)
        if source is None:
            raise ReadOnlyError(
                source=source_name,
                item_id=item_id,
                message=f"{_provider_title(source_name)} is not connected, so its items cannot "
                "be changed.",
            )
        if not _declares(source_name, op):
            raise _cannot(source_name, item_id, op)
        external_id = row.get("external_id")
        if not external_id:
            raise AdapterError(
                backend=source_name,
                message=f"cannot resolve item: external_id missing on row {row['id']}",
            )
        external_url = str(row["external_url"]) if row.get("external_url") else None
        argument = REMOTE_WRITES[op].argument
        call: dict[str, Any] = {"external_id": str(external_id), "external_url": external_url}
        if argument is not None:
            call[argument] = kwargs[argument]
        try:
            return await getattr(source, op)(**call)
        except NotImplementedError as e:
            raise _cannot(source_name, item_id, op) from e

    async def _apply_mutation(
        self,
        item_id: ItemId,
        *,
        op: str,
        field_updates: dict[str, Any],
        remote_kwargs: dict[str, Any],
        expected_updated_at: datetime | None = None,
    ) -> Item:
        """Shared load -> merge -> branch -> reload -> enrich for state mutations.

        On a remote source the write lock is held across the remote write and the
        cache write, and the item is held from a sync running meanwhile, so the
        sync cannot clobber the new row with stale upstream data.
        """

        async def apply(row: dict[str, Any]) -> None:
            source = str(row["source"])
            merged = {**row, **field_updates}
            if is_local(source):
                await self._write_cache_row(merged)
                return
            await self._remote_write(row, op, **remote_kwargs)
            async with self._healing_drift(op, source, str(item_id)):
                await self._write_cache_row(merged)

        await self._gated(
            str(item_id), op, apply, local_only=False, expected_updated_at=expected_updated_at
        )
        updated = await self._read_back(str(item_id), "between write and read-back")
        return await self._enrich(row_to_item(updated))

    async def _edit_local(
        self,
        item_id: ItemId | str,
        expected_updated_at: datetime | None,
        build: Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]],
        *,
        op: str,
    ) -> dict[str, Any]:
        """Edit one local item through the write gate and return the row as stored afterwards.

        ``build`` gets the latest row (already checked against ``expected_updated_at``) and
        returns the fields to change, ``{}`` when it changed a table beside the row (tags), or
        ``None`` to change nothing. ``updated_at`` moves only on a real change, so repeating an
        edit keeps the version another client's ``If-Match`` holds.
        """
        iid = str(item_id)
        await self._require_local(iid)

        async def apply(row: dict[str, Any]) -> None:
            changes = await build(row)
            if changes and all(row.get(key) == value for key, value in changes.items()):
                changes = None
            if changes is not None:
                merged = {**row, **changes, "updated_at": self._clock().isoformat()}
                await self._write_local_row(merged)

        await self._gated(iid, op, apply, local_only=True, expected_updated_at=expected_updated_at)
        return await self._read_back(iid, "between write and read-back")

    async def _get_or_create_tag(self, name: str) -> Tag:
        existing = await self._cache.get_tag_by_name(name)
        if existing is not None:
            return row_to_tag(existing)
        # A concurrent writer may have created it first; the id that is stored wins.
        tag_id = await self._cache.upsert_tag(id=str(new_tag_id()), name=name)
        return row_to_tag({"id": tag_id, "name": name})

    async def _tag_set(self, item_id: ItemId | str) -> frozenset[str]:
        return frozenset(await self._cache.get_item_tag_ids(str(item_id)))

    async def _enrich(self, item: Item) -> Item:
        """Attach tag_ids from item_tags to the freshly-loaded item."""
        tag_id_list = await self._cache.get_item_tag_ids(str(item.id))
        return replace_tag_ids(item, frozenset(TagId(t) for t in tag_id_list))
