"""Item / project / tag / link mutations — local plus remote write-through."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._row import (
    iso_to_dt,
    replace_tag_ids,
    row_to_item,
    row_to_project,
    row_to_tag,
)
from notesmcp.aggregator.agent_rules import ensure_may_review, guard
from notesmcp.aggregator.locks import LockRegistry
from notesmcp.aggregator.provider import LOCAL_SOURCE, SourceProvider, is_local
from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.clock import Clock
from notesmcp.core.errors import (
    AdapterError,
    AlreadyReviewedError,
    BlockedByDependenciesError,
    ConflictError,
    NotFoundError,
    ReadOnlyError,
    StaleWriteError,
    ValidationError,
)
from notesmcp.core.ids import (
    ItemId,
    ProjectId,
    TagId,
    new_item_id,
    new_project_id,
    new_tag_id,
)
from notesmcp.core.models import (
    DEFAULT_LINK_TYPE,
    Item,
    LinkType,
    Project,
    Tag,
    first_line,
    normalize_tag_name,
    normalize_tag_names,
    require_text,
    require_unique_sibling_name,
    validate_assignee,
    validate_body,
    validate_project_name,
    validate_title,
)
from notesmcp.core.recurrence import next_due, parse_rule
from notesmcp.core.wikilinks import extract_wikilink_titles
from notesmcp.security.scope import (
    ScopeError,
    current_actor,
    current_request_id,
    guard_methods,
    is_agent,
)

if TYPE_CHECKING:
    from notesmcp.aggregator.sync import SyncCollaborator
    from notesmcp.cache.unified import UnifiedCache

WIKILINK_ORIGIN = "wikilink"

logger = logging.getLogger(__name__)


def _coerce_link_type(value: LinkType | str) -> LinkType:
    """Accept either a LinkType member or its string value; raise ValidationError on miss."""
    if isinstance(value, LinkType):
        return value
    try:
        return LinkType(value)
    except ValueError as e:
        raise ValidationError(field="link_type", reason=f"unknown link_type: {value!r}") from e


def validate_idempotency_key(key: str) -> str:
    """Keys are short opaque strings chosen by the caller, stored per API key.

    The caller's key prefix is part of the stored key, so two API keys reusing the same string
    never see each other's results.
    """
    cleaned = require_text(key, "idempotency_key").strip()
    if not cleaned or len(cleaned) > 200:
        raise ValidationError(field="idempotency_key", reason="must be 1-200 characters")
    actor = current_actor()
    return f"{actor.prefix}:{cleaned}" if actor is not None else cleaned


def _instant(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value.astimezone(UTC) if value.tzinfo else value).isoformat()


def _fingerprint(fields: dict[str, Any]) -> str:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _item_request_hash(
    *,
    title: str | None,
    body: str | None,
    project_id: ProjectId | None,
    tags: Iterable[str],
    is_task: bool,
    due_at: datetime | None,
    snoozed_until: datetime | None,
    priority: str | None = None,
) -> str:
    """Fingerprint of an item create; title whitespace, tag case and tag order do not count.

    ``priority`` joins the fingerprint only when given, so older stored keys replay as before.
    """
    fields: dict[str, Any] = {
        "title": (title or "").strip(),
        "body": body or "",
        "project_id": str(project_id) if project_id is not None else None,
        "tags": sorted({normalize_tag_name(t) for t in tags}),
        "is_task": is_task,
        "due_at": _instant(due_at),
        "snoozed_until": _instant(snoozed_until),
    }
    if priority is not None:
        fields["priority"] = priority
    return _fingerprint(fields)


def _project_request_hash(*, name: str, parent_id: ProjectId | None) -> str:
    """Fingerprint of a project create; surrounding whitespace in the name does not count."""
    return _fingerprint(
        {"name": name.strip(), "parent_id": str(parent_id) if parent_id is not None else None}
    )


# Item operations whose first argument is the item id unless noted in _ITEM_ARG.
_LOGGED_OPS = frozenset(
    {
        "add_item",
        "update_item",
        "set_body",
        "archive_item",
        "restore_item",
        "unsnooze",
        "mark_done",
        "mark_undone",
        "snooze",
        "set_due",
        "add_comment",
        "set_assignee",
        "set_remote_status",
        "add_remote_label",
        "remove_remote_label",
        "set_remote_repeat",
        "set_project",
        "add_tags",
        "remove_tags",
        "add_dependency",
        "remove_dependency",
        "set_parent",
        "link_items",
        "unlink_items",
    }
)
_ITEM_ARG = {
    "add_dependency": ("blocked_id", 1),
    "remove_dependency": ("blocked_id", 1),
    "link_items": ("from_item_id", None),
    "unlink_items": ("from_item_id", None),
}


# The operations a provider may implement for a remote write; a name outside this set is a typo.
REMOTE_OPS = frozenset(
    {
        "mark_done",
        "mark_undone",
        "set_body",
        "set_due",
        "add_comment",
        "set_assignee",
        "set_remote_status",
        "set_repeat",
        "add_remote_label",
        "remove_remote_label",
    }
)

# Item columns whose change a person can accept or revert from the Inbox.
_REVIEWED_FIELDS = (
    "title",
    "body",
    "is_task",
    "done",
    "due_at",
    "snoozed_until",
    "project_id",
    "archived",
)
# Operations that carry no reviewable diff (they touch other tables or the remote only).
_NO_DIFF_OPS = frozenset(
    {
        "add_comment",
        "set_assignee",
        "set_remote_status",
        "add_remote_label",
        "remove_remote_label",
        "set_remote_repeat",
        "add_dependency",
        "remove_dependency",
        "set_parent",
        "link_items",
        "unlink_items",
    }
)


def _logged_item_id(op: str, args: tuple[Any, ...], kwargs: dict[str, Any], result: Any) -> str:
    if op == "add_item":
        return str(getattr(result, "id", "") or "")
    name, position = _ITEM_ARG.get(op, ("item_id", 0))
    raw = kwargs.get(name)
    if raw is None and position is not None and len(args) > position:
        raw = args[position]
    if raw is None and args and name != "from_item_id":
        raw = args[0]
    return str(raw or "")


async def _item_state(self: WritesCollaborator, item_id: str) -> dict[str, Any] | None:
    row = await self._cache.get_item_row(item_id)
    if row is None:
        return None
    state = {
        f: (bool(row[f]) if f in {"is_task", "done", "archived"} else row[f])
        for f in _REVIEWED_FIELDS
    }
    state["tags"] = (await self._cache.get_tag_names_for_items([item_id])).get(item_id, [])
    return state


async def _snapshot_before(
    self: WritesCollaborator, op: str, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> dict[str, Any] | None:
    """The item as it was before a logged write, so the change can be diffed and reverted."""
    if op not in _LOGGED_OPS or op in _NO_DIFF_OPS or op == "add_item":
        return None
    item_id = _logged_item_id(op, args, kwargs, None)
    return await _item_state(self, item_id) if item_id else None


async def _record_refusal(
    self: WritesCollaborator,
    op: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    refusal: ScopeError,
) -> None:
    """Log that a key was refused an item write, over MCP as well as HTTP."""
    actor = refusal.actor
    if actor is None or op not in _LOGGED_OPS or op == "add_item":
        return
    item_id = _logged_item_id(op, args, kwargs, None)
    if not item_id or await self._cache.get_item_row(item_id) is None:
        return  # a refusal on an id that does not exist would only pad the change log
    await self._cache.record_item_change(
        item_id=item_id,
        op=f"refused:{op}:{refusal.needed}",
        actor_prefix=actor.prefix,
        actor_label=actor.label,
        request_id=current_request_id(),
        by_agent=is_agent(actor),
    )
    refusal.logged = True


async def _record_change(
    self: WritesCollaborator,
    op: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    result: Any,
    before: dict[str, Any] | None = None,
) -> None:
    """After a successful item write, log which key made it and what it changed."""
    if op not in _LOGGED_OPS:
        return
    if op in {"add_dependency", "remove_dependency"} and result is False:
        return  # the edge was already as asked, so nothing changed to log
    item_id = _logged_item_id(op, args, kwargs, result)
    if not item_id:
        return
    diff: dict[str, Any] | None = None
    if op == "add_item":
        diff = {"__created__": [None, str(getattr(result, "title", ""))]}
    elif before is not None:
        after = await _item_state(self, item_id)
        if after is not None:
            diff = {k: [before[k], after[k]] for k in after if before.get(k) != after[k]} or None
        if diff is None:
            return  # nothing a person could review changed, so there is nothing to log
    actor = current_actor()
    await self._cache.record_item_change(
        item_id=item_id,
        op=op,
        actor_prefix=actor.prefix if actor else "system",
        actor_label=actor.label if actor else "system",
        request_id=current_request_id(),
        by_agent=is_agent(actor),
        diff=diff,
    )


@guard_methods(
    needed="write",
    read_only=frozenset({"list_links", "get_project", "wikilink_warnings"}),
    skip=frozenset({"refresh_wikilinks"}),
    after=_record_change,
    before=_snapshot_before,
    on_refused=_record_refusal,
)
class WritesCollaborator:
    """All item / project / tag / link / dependency mutations plus row writers."""

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        sources: dict[str, SourceProvider],
        clock: Clock,
        zone: tzinfo,
        locks: LockRegistry,
        sync: SyncCollaborator,
        idempotency_ttl: timedelta,
    ) -> None:
        self._cache = cache
        self._sources = sources
        self._clock = clock
        self._zone = zone
        self._locks = locks
        self._sync = sync
        self._idempotency_ttl = idempotency_ttl
        # Checking a project name and writing it must not interleave with another such pair.
        self._project_names = asyncio.Lock()
        self._review_lock = asyncio.Lock()

    # --- row-write helpers ---------------------------------------------

    async def _write_local_row(self, merged: dict[str, Any]) -> None:
        """Persist an existing local row using the merged dict."""
        await self._cache.upsert_item(
            id=str(merged["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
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

    def _lock(self, source: str) -> asyncio.Lock:
        """Per-source write lock (created on demand for sources not configured at startup)."""
        return self._locks[source]

    @staticmethod
    def _check_expected(row: dict[str, Any], expected: datetime | None) -> None:
        """Optimistic concurrency: refuse to overwrite an item changed since the caller read it."""
        if expected is None:
            return
        current = iso_to_dt(row.get("updated_at"))
        if current != expected:
            raise StaleWriteError(
                item_id=str(row["id"]), current_updated_at=current.isoformat() if current else None
            )

    async def _replayed_target(self, kind: str, key: str, request_hash: str) -> str | None:
        """Id a live earlier create with this key made; a reuse with other input is refused."""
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
        return record.target_id

    async def _remember_key(self, kind: str, key: str, target_id: str, request_hash: str) -> None:
        now = self._clock()
        await self._cache.record_idempotency_key(
            kind=kind,
            key=key,
            target_id=target_id,
            request_hash=request_hash,
            now=now,
            expire_before=now - self._idempotency_ttl,
        )

    async def _require_item(self, item_id: str) -> dict[str, Any]:
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        return row

    async def _require_local(self, item_id: str) -> dict[str, Any]:
        row = await self._require_item(item_id)
        if not is_local(str(row["source"])):
            raise ReadOnlyError(source=str(row["source"]), item_id=item_id)
        return row

    async def _require_local_project(self, project_id: str) -> dict[str, Any]:
        row = await self._cache.get_project_row(project_id)
        if row is None:
            raise NotFoundError(f"project not found: {project_id}")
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
                    f"{op} works on items synced from a provider (github, azure, notion, "
                    f"todoist); item {row['id']} is a local item. Use update_item for local "
                    "fields and tags."
                ),
            )

    async def _remote_write(self, row: dict[str, Any], op: str, **kwargs: Any) -> None:
        """Route a write to the source provider; surface NotConfigured / unsupported.

        - `NotConfiguredError` (stub source) propagates as-is so MCP / web map it
          to the existing `source_not_configured` error code.
        - `NotImplementedError` from the provider → ReadOnlyError (provider
          doesn't support this operation on this item type).
        - Missing remote provenance on the cache row (`external_id`) → AdapterError;
          providers raise the same for a missing `external_url`, so both
          cache-corruption symptoms surface uniformly.
        """
        if op not in REMOTE_OPS:
            raise ValueError(f"unknown remote write op: {op!r}")
        source_name = str(row["source"])
        source = self._sources.get(source_name)
        if source is None:
            raise ReadOnlyError(source=source_name, item_id=str(row["id"]))
        method = getattr(source, op, None)
        if method is None:
            raise ReadOnlyError(source=source_name, item_id=str(row["id"]))
        external_id = row.get("external_id")
        if not external_id:
            raise AdapterError(
                backend=source_name,
                message=f"cannot resolve item: external_id missing on row {row['id']}",
            )
        external_url = str(row["external_url"]) if row.get("external_url") else None
        try:
            await method(external_id=str(external_id), external_url=external_url, **kwargs)
        except NotImplementedError as e:
            raise ReadOnlyError(source=source_name, item_id=str(row["id"])) from e

    # --- item capture / state ------------------------------------------

    async def add_item(
        self,
        *,
        title: str | None = None,
        body: str | None = None,
        project_id: ProjectId | None = None,
        tags: Iterable[str] = (),
        is_task: bool = False,
        due_at: datetime | None = None,
        snoozed_until: datetime | None = None,
        idempotency_key: str | None = None,
        priority: str | None = None,
    ) -> Item:
        await guard(self._cache, "add_item", item_id="new", synced=False, is_note=not is_task)
        if priority is not None and priority not in PRIORITY_LEVELS:
            raise ValidationError(
                field="priority", reason=f"must be one of {', '.join(PRIORITY_LEVELS)}"
            )
        if idempotency_key is None:
            item = await self._add_item(
                title=title,
                body=body,
                project_id=project_id,
                tags=tags,
                is_task=is_task,
                due_at=due_at,
                snoozed_until=snoozed_until,
            )
            await self._ensure_priority(str(item.id), priority)
            return item
        key = validate_idempotency_key(idempotency_key)
        tags = tuple(tags)
        request_hash = _item_request_hash(
            title=title,
            body=body,
            project_id=project_id,
            tags=tags,
            is_task=is_task,
            due_at=due_at,
            snoozed_until=snoozed_until,
            priority=priority,
        )
        async with self._lock(LOCAL_SOURCE):
            seen = await self._replayed_target("item", key, request_hash)
            if seen is not None:
                row = await self._cache.get_item_row(seen)
                if row is not None:
                    await self._ensure_priority(seen, priority)
                    return await self._enrich(row_to_item(row))
            item = await self._add_item(
                title=title,
                body=body,
                project_id=project_id,
                tags=tags,
                is_task=is_task,
                due_at=due_at,
                snoozed_until=snoozed_until,
            )
            await self._remember_key("item", key, str(item.id), request_hash)
            await self._ensure_priority(str(item.id), priority)
            return item

    async def _ensure_priority(self, item_id: str, level: str | None) -> None:
        """Make ``level`` the item's priority; a no-op when none is asked for or already set."""
        if level is None:
            return
        if (await self._cache.get_priorities([item_id])).get(item_id) != level:
            await self._cache.set_priority(item_id, level)

    async def _add_item(
        self,
        *,
        title: str | None,
        body: str | None,
        project_id: ProjectId | None,
        tags: Iterable[str],
        is_task: bool,
        due_at: datetime | None,
        snoozed_until: datetime | None,
    ) -> Item:
        body = validate_body(body)
        effective_title = validate_title(title or first_line(body))
        if project_id is not None:
            proj = await self._cache.get_project_row(str(project_id))
            if proj is None:
                raise NotFoundError(f"project not found: {project_id}")
        if snoozed_until is not None and snoozed_until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")

        tag_ids_list: list[TagId] = []
        for t in normalize_tag_names(tags):
            tag = await self._get_or_create_tag(t)
            tag_ids_list.append(tag.id)
        tag_ids = frozenset(tag_ids_list)

        now = self._clock()
        new_id = new_item_id()
        await self._cache.upsert_item(
            id=str(new_id),
            source=LOCAL_SOURCE,
            external_id=None,
            title=effective_title,
            body=body,
            is_task=is_task,
            done=False,
            done_at=None,
            due_at=due_at,
            snoozed_until=snoozed_until,
            project_id=str(project_id) if project_id is not None else None,
            assigned_to_me=False,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        for tid in tag_ids:
            await self._cache.add_item_tag(item_id=str(new_id), tag_id=str(tid))
        row = await self._cache.get_item_row(str(new_id))
        if row is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {new_id} vanished immediately after create",
            )
        await self.refresh_wikilinks(str(new_id), body)
        item = row_to_item(row)
        return replace_tag_ids(item, tag_ids)

    async def duplicate_item(self, item_id: ItemId | str, *, title_suffix: str = " (copy)") -> Item:
        """Clone an item's editable fields into a fresh LOCAL item.

        Cross-source items are copied to local (the source stays untouched);
        the caller gets a workspace they own outright. Not copied: done state,
        due_at, snoozed_until, dependencies, links.
        """
        source_row = await self._cache.get_item_row(str(item_id))
        if source_row is None:
            raise NotFoundError(f"item not found: {item_id}")
        source_tag_ids = set(await self._cache.get_item_tag_ids(str(item_id)))
        tag_names = [
            str(row["name"])
            for row in await self._cache.list_tag_rows()
            if str(row["id"]) in source_tag_ids
        ]
        pid = source_row.get("project_id")
        return await self.add_item(
            title=(str(source_row.get("title") or "")) + title_suffix,
            body=str(source_row.get("body") or ""),
            project_id=ProjectId(str(pid)) if pid else None,
            tags=tag_names,
            is_task=bool(source_row.get("is_task")),
        )

    async def update_item(
        self,
        item_id: ItemId | str,
        *,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        """Edit user-editable fields on a local item.

        The read-merge-write runs under the local write lock, so concurrent edits to different
        fields all land; ``expected_updated_at`` additionally rejects an edit made against a
        stale read with ``ConflictError``.
        """
        iid = str(item_id)
        async with self._lock(LOCAL_SOURCE):
            row = await self._cache.get_item_row(iid)
            if row is None:
                raise NotFoundError(f"item not found: {iid}")
            if not is_local(str(row["source"])):
                raise ReadOnlyError(source=str(row["source"]), item_id=iid)
            self._check_expected(row, expected_updated_at)

            fields: dict[str, Any] = {"updated_at": self._clock().isoformat()}
            fields["title"] = row["title"] if title is None else validate_title(str(title))
            if body is not None:
                fields["body"] = validate_body(body)
            if is_task is not None:
                fields["is_task"] = is_task

            merged = {**row, **fields}
            await self._write_local_row(merged)
            if body is not None:
                await self.refresh_wikilinks(iid, body)
        updated = await self._cache.get_item_row(iid)
        if updated is None:
            # Post-write invariant: raise explicitly (an assert vanishes under `python -O`).
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {iid} vanished between update and read-back",
            )
        return await self._enrich(row_to_item(updated))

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

        On a remote source the per-source lock is held across the remote write
        and the cache write so an in-flight sync cannot clobber the new row
        with stale upstream data.
        """
        first = await self._require_item(str(item_id))
        source = str(first["source"])
        await self._guard_row(first, op)
        async with self._lock(source):
            # Re-read inside the lock: the row we merge into must be the latest committed one.
            row = await self._require_item(str(item_id))
            self._check_expected(row, expected_updated_at)
            merged = {**row, **field_updates}
            if not is_local(source):
                await self._remote_write(row, op, **remote_kwargs)
            await self._write_cache_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(row_to_item(updated))

    async def set_body(
        self, item_id: ItemId, body: str, *, expected_updated_at: datetime | None = None
    ) -> Item:
        now = self._clock()
        item = await self._apply_mutation(
            item_id,
            op="set_body",
            field_updates={"body": body, "updated_at": now.isoformat()},
            remote_kwargs={"body": body},
            expected_updated_at=expected_updated_at,
        )
        await self.refresh_wikilinks(str(item_id), body)
        return item

    async def archive_item(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> None:
        async with self._lock(LOCAL_SOURCE):
            row = await self._require_local(str(item_id))
            self._check_expected(row, expected_updated_at)
            await guard(
                self._cache,
                "archive_item",
                item_id=str(item_id),
                synced=False,
                is_note=not row["is_task"],
            )
            merged = {**row, "archived": True, "updated_at": self._clock().isoformat()}
            await self._write_local_row(merged)

    async def restore_item(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> None:
        """Undo ``archive_item``."""
        async with self._lock(LOCAL_SOURCE):
            row = await self._require_local(str(item_id))
            self._check_expected(row, expected_updated_at)
            merged = {**row, "archived": False, "updated_at": self._clock().isoformat()}
            await self._write_local_row(merged)

    async def revert_change(self, change_id: int) -> None:
        """Undo one logged change; reviews run one at a time so a change is never applied twice."""
        async with self._review_lock:
            await self._revert_change(change_id)

    async def accept_change(self, change_id: int) -> None:
        """Mark an agent's change as seen and kept."""
        async with self._review_lock:
            await self._accept_change(change_id)

    async def _revert_change(self, change_id: int) -> None:
        """Undo one logged change by restoring the values it replaced.

        Refused when the item no longer holds the values the change produced (someone edited it
        since), so a revert can never clobber later work.
        """
        change = await self._cache.get_change(change_id)
        if change is None:
            raise NotFoundError(f"change not found: {change_id}")
        ensure_may_review(change)
        if change["reviewed_at"] is not None:
            raise AlreadyReviewedError("this change was already reviewed")
        diff = json.loads(change["diff"]) if change["diff"] else None
        if not diff:
            raise ValidationError(field="change", reason="this change cannot be reverted")
        item_id = ItemId(str(change["item_id"]))
        if "__created__" in diff:
            await self.archive_item(item_id)
        else:
            current = await _item_state(self, str(item_id))
            if current is None:
                raise NotFoundError(f"item not found: {item_id}")
            for field, (_, new) in diff.items():
                if current.get(field) != new:
                    raise ConflictError(f"{field} changed since this edit; revert it by hand")
            await self._apply_inverse(item_id, diff)
        await self._cache.mark_change_reviewed(change_id, "reverted")

    async def _accept_change(self, change_id: int) -> None:
        change = await self._cache.get_change(change_id)
        if change is None:
            raise NotFoundError(f"change not found: {change_id}")
        ensure_may_review(change)
        if str(change["op"]).startswith("refused:") or not change["diff"]:
            raise ConflictError(
                "this entry records a refused request, not a queued change; nothing to accept"
            )
        if not await self._cache.mark_change_reviewed(change_id, "accepted"):
            raise AlreadyReviewedError("this change was already reviewed")

    async def _apply_inverse(self, item_id: ItemId, diff: dict[str, Any]) -> None:
        core = {k: diff[k][0] for k in ("title", "body", "is_task") if k in diff}
        if core:
            await self.update_item(item_id, **core)
        if "due_at" in diff:
            old = diff["due_at"][0]
            await self.set_due(item_id, iso_to_dt(old))
        if "done" in diff:
            if diff["done"][0]:
                await self.mark_done(item_id, force=True)
            else:
                await self.mark_undone(item_id)
        if "archived" in diff:
            if diff["archived"][0]:
                await self.archive_item(item_id)
            else:
                await self.restore_item(item_id)
        if "project_id" in diff:
            old_project = diff["project_id"][0]
            await self.set_project(item_id, ProjectId(old_project) if old_project else None)
        if "snoozed_until" in diff:
            old_snooze = diff["snoozed_until"][0]
            restored = iso_to_dt(old_snooze)
            # A snooze that has run out since is the same as none: it cannot be set again.
            if restored is not None and restored > self._clock():
                await self.snooze(item_id, restored)
            else:
                await self.unsnooze(item_id)
        if "tags" in diff:
            old_tags, new_tags = set(diff["tags"][0]), set(diff["tags"][1])
            if old_tags - new_tags:
                await self.add_tags(item_id, sorted(old_tags - new_tags))
            if new_tags - old_tags:
                await self.remove_tags(item_id, sorted(new_tags - old_tags))

    async def mark_done(
        self,
        item_id: ItemId,
        *,
        force: bool = False,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        row = await self._require_item(str(item_id))
        self._check_expected(row, expected_updated_at)
        if not bool(row["is_task"]):
            raise ValidationError(
                field="is_task",
                reason=(
                    "Only tasks can be marked done. This item is a note; turn it into a task first."
                ),
            )
        if bool(row["done"]):
            return await self._enrich(row_to_item(row))  # already done: keep its done time
        if not force:
            blocker_ids = await self._cache.list_blockers(item_id=str(item_id))
            blocker_rows = {
                str(r["id"]): r for r in await self._cache.get_item_rows_by_ids(list(blocker_ids))
            }
            unresolved: list[ItemId] = []
            for bid in blocker_ids:
                blocker_row = blocker_rows.get(str(bid))
                if (
                    blocker_row is not None
                    and bool(blocker_row["is_task"])
                    and not bool(blocker_row["done"])
                    and not bool(blocker_row["archived"])
                ):
                    unresolved.append(ItemId(bid))
            if unresolved:
                raise BlockedByDependenciesError(blocker_ids=tuple(unresolved))
        now = self._clock()
        done = await self._apply_mutation(
            item_id,
            op="mark_done",
            field_updates={
                "done": True,
                "done_at": now.isoformat(),
                "updated_at": now.isoformat(),
            },
            remote_kwargs={},
            expected_updated_at=expected_updated_at,
        )
        # Shielded: a client leaving mid-request must not strand a follow-up without its rule.
        await asyncio.shield(self._spawn_next_occurrence(done))
        return done

    async def _spawn_next_occurrence(self, done: Item) -> None:
        """Completing a repeating task creates the next one, due at the next occurrence."""
        key = str(done.id)
        rule_text = (await self._cache.get_recurrences([key])).get(key)
        if rule_text is None or await self._cache.get_spawn(key) is not None:
            return
        rule = parse_rule(rule_text)
        now = self._clock()
        due = next_due(rule, done.due_at or now, after=now, zone=self._zone)
        names = {str(r["id"]): str(r["name"]) for r in await self._cache.list_tag_rows()}
        priority = (await self._cache.get_priorities([key])).get(key)
        follow_up = await self.add_item(
            title=done.title,
            body=done.body,
            project_id=done.project_id,
            tags=[names[str(t)] for t in done.tag_ids if str(t) in names],
            is_task=True,
            due_at=due,
            priority=priority,
        )
        await self._cache.set_recurrence(str(follow_up.id), rule.key())
        await self._cache.record_spawn(key, str(follow_up.id))

    async def _withdraw_next_occurrence(self, item_id: ItemId) -> None:
        """Reopening a repeating task takes back the follow-up its completion created."""
        key = str(item_id)
        follow_up = await self._cache.get_spawn(key)
        if follow_up is None:
            return
        row = await self._cache.get_item_row(follow_up)
        if row is not None and not bool(row["done"]) and not bool(row["archived"]):
            await self.archive_item(ItemId(follow_up))
        await self._cache.clear_spawn(key)

    async def mark_undone(
        self, item_id: ItemId, *, expected_updated_at: datetime | None = None
    ) -> Item:
        now = self._clock()
        reopened = await self._apply_mutation(
            item_id,
            op="mark_undone",
            field_updates={
                "done": False,
                "done_at": None,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={},
            expected_updated_at=expected_updated_at,
        )
        await self._withdraw_next_occurrence(item_id)
        return reopened

    async def snooze(
        self, item_id: ItemId, until: datetime, *, expected_updated_at: datetime | None = None
    ) -> Item:
        if until <= self._clock():
            raise ValidationError(field="snoozed_until", reason="must be in the future")
        async with self._lock(LOCAL_SOURCE):
            row = await self._require_local(str(item_id))
            self._check_expected(row, expected_updated_at)
            now = self._clock()
            merged = {
                **row,
                "snoozed_until": until.isoformat(),
                "updated_at": now.isoformat(),
            }
            await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(row_to_item(updated))

    async def unsnooze(
        self, item_id: ItemId | str, *, expected_updated_at: datetime | None = None
    ) -> Item:
        """Clear an item's snooze so default reads surface it again."""
        async with self._lock(LOCAL_SOURCE):
            row = await self._require_local(str(item_id))
            self._check_expected(row, expected_updated_at)
            if row.get("snoozed_until") is None:
                return await self._enrich(row_to_item(row))
            now = self._clock()
            merged = {**row, "snoozed_until": None, "updated_at": now.isoformat()}
            await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(row_to_item(updated))

    async def set_due(self, item_id: ItemId, due: datetime | None) -> Item:
        now = self._clock()
        return await self._apply_mutation(
            item_id,
            op="set_due",
            field_updates={
                "due_at": due.isoformat() if due else None,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={"due_at": due},
        )

    # --- remote-only write-through (no local mirror) -------------------

    async def add_comment(
        self, item_id: ItemId, body: str, *, idempotency_key: str | None = None
    ) -> None:
        """Append a comment to the remote item. No local cache change.

        Comments are append-only on every supported remote and have no
        first-class representation in the unified cache, so this skips
        ``_apply_mutation`` and just calls ``_remote_write``.
        """
        row = await self._require_item(str(item_id))
        self._require_provider_item(row, "add_comment")
        await self._guard_row(row, "add_comment")
        key = validate_idempotency_key(idempotency_key) if idempotency_key is not None else None
        request_hash = _fingerprint({"item_id": str(item_id), "body": body})
        async with self._locks[str(row["source"])]:
            if key is not None and await self._replayed_target("comment", key, request_hash):
                return
            await self._remote_write(row, op="add_comment", body=body)
            if key is not None:
                await self._remember_key("comment", key, str(item_id), request_hash)

    async def set_assignee(self, item_id: ItemId, assignee: str | None) -> Item:
        """Set or clear the remote assignee. Local ``assigned_to_me`` is
        recomputed from the new value vs the source's known identity.

        Identity match delegates to the source via ``identity_matches`` so
        per-source canonicalisation (Azure UPN is case-insensitive, GitHub
        login is case-sensitive, etc.) stays consistent with whatever the
        sync path uses. Sources that don't define it fall back to plain
        case-sensitive equality.
        """
        row = await self._require_item(str(item_id))
        if is_local(str(row["source"])):
            return await self._set_local_assignee(item_id, assignee)
        self._require_provider_item(row, "set_assignee")
        now = self._clock()
        source = self._sources.get(str(row["source"]))
        is_me = False
        if assignee and source is not None:
            matcher = getattr(source, "identity_matches", None)
            if callable(matcher):
                is_me = bool(matcher(assignee))
            else:
                my_identity = getattr(source, "identity", "")
                is_me = bool(my_identity) and assignee == my_identity
        return await self._apply_mutation(
            item_id,
            op="set_assignee",
            field_updates={
                "assigned_to_me": 1 if is_me else 0,
                "updated_at": now.isoformat(),
            },
            remote_kwargs={"assignee": assignee},
        )

    async def _set_local_assignee(self, item_id: ItemId, assignee: str | None) -> Item:
        """A local item's assignee is free text kept beside it; empty clears it."""
        name = validate_assignee(assignee)
        await self._cache.set_assignee(str(item_id), name)
        return await self._apply_mutation(
            item_id,
            op="set_assignee",
            field_updates={"updated_at": self._clock().isoformat()},
            remote_kwargs={},
        )

    async def set_remote_status(self, item_id: ItemId, status: str) -> None:
        """Push a status string to the remote source's native state machine.

        Status semantics differ per source (github = state_reason, azure =
        System.State, notion = Status property option). The local cache row
        has no status column, so after the remote write returns we fire a
        non-blocking on-access sync for that source — that way the cache's
        derived ``done`` / ``open`` state catches up without the caller
        having to remember to ``sync_source`` separately.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        self._require_provider_item(row, "set_remote_status")
        await self._guard_row(row, "set_remote_status")
        async with self._locks[source_name]:
            await self._remote_write(row, op="set_remote_status", status=status)
        # Best-effort post-write sync. Errors here must not mask the success
        # of the remote write; _on_access_sync already swallows failures. We
        # piggy-back on the existing strong-ref set so the task isn't GC'd
        # mid-flight.
        self._sync.spawn_on_access_sync(source_name)

    async def set_remote_repeat(self, item_id: ItemId, phrase: str | None) -> None:
        """Make a provider task repeat at its source (Todoist repeats the task itself)."""
        row = await self._require_item(str(item_id))
        self._require_provider_item(row, "set_remote_repeat")
        await self._guard_row(row, "set_remote_repeat")
        async with self._locks[str(row["source"])]:
            await self._remote_write(row, op="set_repeat", phrase=phrase)

    async def add_remote_label(self, item_id: ItemId, label: str) -> Item:
        """Add a label to the remote item AND mirror as a local tag.

        Failure mode: if the remote write succeeds but the local tag mirror
        raises, the divergence is logged at ERROR with ``tag_mirror_drift``
        (full traceback via ``logger.exception``) and the original exception
        propagates. The next full source sync re-derives tags from the
        remote, healing the local state.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        self._require_provider_item(row, "add_remote_label")
        await self._guard_row(row, "add_remote_label")
        async with self._locks[source_name]:
            await self._remote_write(row, op="add_remote_label", label=label)
            try:
                tag = await self._get_or_create_tag(normalize_tag_name(label))
                await self._cache.add_item_tag(item_id=str(item_id), tag_id=str(tag.id))
            except Exception:
                logger.exception(
                    "tag_mirror_drift",
                    extra={
                        "op": "add_remote_label",
                        "source": source_name,
                        "item_id": str(item_id),
                        "label": label,
                        "hint": "remote write succeeded; cache mirror failed — next sync will heal",
                    },
                )
                raise
        refreshed = await self._cache.get_item_row(str(item_id))
        if refreshed is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between remote write and read-back",
            )
        return await self._enrich(row_to_item(refreshed))

    async def remove_remote_label(self, item_id: ItemId, label: str) -> Item:
        """Remove a label from the remote item AND drop the matching local tag.

        Same divergence semantics as ``add_remote_label``.
        """
        row = await self._require_item(str(item_id))
        source_name = str(row["source"])
        self._require_provider_item(row, "remove_remote_label")
        await self._guard_row(row, "remove_remote_label")
        async with self._locks[source_name]:
            await self._remote_write(row, op="remove_remote_label", label=label)
            try:
                existing = await self._cache.get_tag_by_name(normalize_tag_name(label))
                if existing is not None:
                    await self._cache.remove_item_tag(
                        item_id=str(item_id), tag_id=str(existing["id"])
                    )
            except Exception:
                logger.exception(
                    "tag_mirror_drift",
                    extra={
                        "op": "remove_remote_label",
                        "source": source_name,
                        "item_id": str(item_id),
                        "label": label,
                        "hint": "remote write succeeded; cache mirror failed — next sync will heal",
                    },
                )
                raise
        refreshed = await self._cache.get_item_row(str(item_id))
        if refreshed is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between remote write and read-back",
            )
        return await self._enrich(row_to_item(refreshed))

    # --- organize -------------------------------------------------------

    async def set_project(self, item_id: ItemId, project_id: ProjectId | None) -> Item:
        async with self._lock(LOCAL_SOURCE):
            row = await self._require_local(str(item_id))
            if project_id is not None:
                proj = await self._cache.get_project_row(str(project_id))
                if proj is None:
                    raise NotFoundError(f"project not found: {project_id}")
            now = self._clock()
            merged = {
                **row,
                "project_id": str(project_id) if project_id is not None else None,
                "updated_at": now.isoformat(),
            }
            await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(row_to_item(updated))

    async def add_tags(
        self,
        item_id: ItemId,
        names: Iterable[str],
        *,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        async with self._lock(LOCAL_SOURCE):
            row = await self._require_local(str(item_id))
            self._check_expected(row, expected_updated_at)
            for n in normalize_tag_names(names):
                tag = await self._get_or_create_tag(n)
                await self._cache.add_item_tag(item_id=str(item_id), tag_id=str(tag.id))
            now = self._clock()
            merged = {**row, "updated_at": now.isoformat()}
            await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(row_to_item(updated))

    async def remove_tags(
        self,
        item_id: ItemId,
        names: Iterable[str],
        *,
        expected_updated_at: datetime | None = None,
    ) -> Item:
        async with self._lock(LOCAL_SOURCE):
            row = await self._require_local(str(item_id))
            self._check_expected(row, expected_updated_at)
            for n in names:
                tag_row = await self._cache.get_tag_by_name(normalize_tag_name(n))
                if tag_row is None:
                    continue
                await self._cache.remove_item_tag(item_id=str(item_id), tag_id=str(tag_row["id"]))
            now = self._clock()
            merged = {**row, "updated_at": now.isoformat()}
            await self._write_local_row(merged)
        updated = await self._cache.get_item_row(str(item_id))
        if updated is None:
            # Post-write invariant: the row just written must exist.
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"item {item_id} vanished between write and read-back",
            )
        return await self._enrich(row_to_item(updated))

    async def add_dependency(
        self,
        blocker_id: ItemId,
        blocked_id: ItemId,
        *,
        expected_updated_at: datetime | None = None,
    ) -> bool:
        # Both items must exist; either being remote is fine for reads but
        # the edge itself is recorded locally and only meaningful for local
        # items. Match ItemService: existence-check both sides.
        blocker = await self._cache.get_item_row(str(blocker_id))
        if blocker is None:
            raise NotFoundError(f"item not found: {blocker_id}")
        blocked = await self._cache.get_item_row(str(blocked_id))
        if blocked is None:
            raise NotFoundError(f"item not found: {blocked_id}")
        self._check_expected(blocked, expected_updated_at)
        if not bool(blocker["is_task"]):
            raise ValidationError(
                field="blocker_id",
                reason="A note cannot block a task because a note can never be marked done. "
                "Turn it into a task first.",
            )
        return await self._cache.add_dependency(
            blocker_id=str(blocker_id), blocked_id=str(blocked_id)
        )

    async def _wikilink_titles(self, body: str) -> list[str]:
        # Markdown parsing is CPU-bound and grows with the note, so it runs off the event loop.
        return await asyncio.to_thread(extract_wikilink_titles, body)

    async def _wikilink_matches(self, body: str) -> dict[str, list[str]]:
        titles = await self._wikilink_titles(body)
        return await self._cache.find_item_ids_by_title(titles) if titles else {}

    async def refresh_wikilinks(self, item_id: str, body: str) -> None:
        """Record ``[[Title]]`` mentions as ``references`` links owned by the wikilink origin."""
        matches = await self._wikilink_matches(body)
        targets = frozenset(
            (ids[0], LinkType.REFERENCES)
            for ids in matches.values()
            if len(ids) == 1 and ids[0] != item_id
        )
        await self._cache.replace_origin_links(
            from_item_id=item_id, links=targets, origin=WIKILINK_ORIGIN, now=self._clock()
        )

    async def wikilink_warnings(self, body: str) -> list[str]:
        """Why a ``[[Title]]`` in ``body`` was not linked: no such item, or more than one."""
        matches = await self._wikilink_matches(body)
        warnings: list[str] = []
        for title in await self._wikilink_titles(body):
            found = matches.get(title.casefold(), [])
            if not found:
                warnings.append(f"[[{title}]] was not linked: no item has that title")
            elif len(found) > 1:
                warnings.append(
                    f"[[{title}]] was not linked: {len(found)} items have that title "
                    "(rename one, or link by id with link_items)"
                )
        return warnings

    async def set_parent(self, item_id: ItemId, parent_id: ItemId | None) -> None:
        """Set or clear an item's parent. Rejects self-parenting and parent cycles."""
        await self.check_parent(item_id, parent_id)
        await self._cache.set_item_parent(
            item_id=str(item_id), parent_id=str(parent_id) if parent_id else None
        )

    async def check_parent(self, item_id: ItemId, parent_id: ItemId | None) -> None:
        """Raise unless ``parent_id`` can become ``item_id``'s parent; changes nothing."""
        if await self._cache.get_item_row(str(item_id)) is None:
            raise NotFoundError(f"item not found: {item_id}")
        if parent_id is not None:
            if str(parent_id) == str(item_id):
                raise ValidationError(field="parent_id", reason="an item cannot be its own parent")
            if await self._cache.get_item_row(str(parent_id)) is None:
                raise NotFoundError(f"item not found: {parent_id}")
            # A cycle exists when this item is already one of the new parent's ancestors.
            ancestor: str | None = str(parent_id)
            seen: set[str] = set()
            while ancestor is not None and ancestor not in seen:
                if ancestor == str(item_id):
                    raise ValidationError(
                        field="parent_id", reason="parent would create a cycle in the hierarchy"
                    )
                seen.add(ancestor)
                row = await self._cache.get_item_row(ancestor)
                ancestor = str(row["parent_item_id"]) if row and row["parent_item_id"] else None

    async def remove_dependency(
        self,
        blocker_id: ItemId,
        blocked_id: ItemId,
        *,
        expected_updated_at: datetime | None = None,
    ) -> bool:
        if expected_updated_at is not None:
            self._check_expected(await self._require_item(str(blocked_id)), expected_updated_at)
        return await self._cache.remove_dependency(
            blocker_id=str(blocker_id), blocked_id=str(blocked_id)
        )

    # --- cross-source links --------------------------------------------

    async def link_items(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType | str = DEFAULT_LINK_TYPE,
    ) -> None:
        """Create a semantic link between two items in any source.

        Self-links raise ValidationError. Both items must exist. Idempotent.
        """
        if from_item_id == to_item_id:
            raise ValidationError(field="to_item_id", reason="cannot link an item to itself")
        kind = _coerce_link_type(link_type)
        if await self._cache.get_item_row(from_item_id) is None:
            raise NotFoundError(f"item not found: {from_item_id}")
        if await self._cache.get_item_row(to_item_id) is None:
            raise NotFoundError(f"item not found: {to_item_id}")
        await self._cache.add_link(
            from_item_id=from_item_id,
            to_item_id=to_item_id,
            link_type=kind,
            now=self._clock(),
        )

    async def unlink_items(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType | str,
    ) -> bool:
        """Remove a link. Returns True if a row was deleted, False otherwise."""
        kind = _coerce_link_type(link_type)
        return await self._cache.remove_link(
            from_item_id=from_item_id,
            to_item_id=to_item_id,
            link_type=kind,
        )

    async def list_links(self, item_id: str) -> dict[str, list[dict[str, Any]]]:
        """All links touching `item_id`, enriched with the other item's title and source."""
        if await self._cache.get_item_row(item_id) is None:
            raise NotFoundError(f"item not found: {item_id}")
        outgoing_rows = await self._cache.list_links_from(item_id)
        incoming_rows = await self._cache.list_links_to(item_id)
        ids = [str(r["to_item_id"]) for r in outgoing_rows]
        ids += [str(r["from_item_id"]) for r in incoming_rows]
        others = {str(r["id"]): r for r in await self._cache.get_item_rows_by_ids(ids)}
        outgoing: list[dict[str, Any]] = []
        for row in outgoing_rows:
            other = others.get(str(row["to_item_id"]))
            outgoing.append(
                {
                    "item_id": row["to_item_id"],
                    "link_type": row["link_type"],
                    "created_at": row["created_at"],
                    "item_title": other["title"] if other else None,
                    "item_source": other["source"] if other else None,
                }
            )
        incoming: list[dict[str, Any]] = []
        for row in incoming_rows:
            other = others.get(str(row["from_item_id"]))
            incoming.append(
                {
                    "item_id": row["from_item_id"],
                    "link_type": row["link_type"],
                    "created_at": row["created_at"],
                    "item_title": other["title"] if other else None,
                    "item_source": other["source"] if other else None,
                }
            )
        return {"outgoing": outgoing, "incoming": incoming}

    # --- projects -------------------------------------------------------

    async def create_project(
        self,
        name: str,
        parent_id: ProjectId | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> Project:
        if idempotency_key is None:
            return await self._create_project(name, parent_id)
        name = validate_project_name(name)  # before the fingerprint reads it
        key = validate_idempotency_key(idempotency_key)
        request_hash = _project_request_hash(name=name, parent_id=parent_id)
        async with self._lock(LOCAL_SOURCE):
            seen = await self._replayed_target("project", key, request_hash)
            if seen is not None:
                row = await self._cache.get_project_row(seen)
                if row is not None:
                    return row_to_project(row)
            project = await self._create_project(name, parent_id)
            await self._remember_key("project", key, str(project.id), request_hash)
            return project

    async def _require_free_name(
        self, name: str, parent_id: str | None, *, exclude_id: str | None = None
    ) -> None:
        """Two active projects under one parent never share a name (ConflictError, 409)."""
        require_unique_sibling_name(
            name, parent_id, await self._cache.list_project_rows(), exclude_id=exclude_id
        )

    async def _create_project(self, name: str, parent_id: ProjectId | None) -> Project:
        async with self._project_names:
            return await self._create_project_locked(name, parent_id)

    async def _create_project_locked(self, name: str, parent_id: ProjectId | None) -> Project:
        name = validate_project_name(name)
        if parent_id is not None:
            parent = await self._cache.get_project_row(str(parent_id))
            if parent is None:
                raise NotFoundError(f"project not found: {parent_id}")
        await self._require_free_name(name, str(parent_id) if parent_id is not None else None)
        now = self._clock()
        pid = new_project_id()
        await self._cache.upsert_project(
            id=str(pid),
            source=LOCAL_SOURCE,
            external_id=None,
            name=name.strip(),
            parent_id=str(parent_id) if parent_id is not None else None,
            archived=False,
            created_at=now,
            updated_at=now,
        )
        row = await self._cache.get_project_row(str(pid))
        if row is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"project {pid} vanished immediately after create",
            )
        return row_to_project(row)

    async def rename_project(self, project_id: ProjectId, name: str) -> Project:
        async with self._project_names:
            return await self._rename_project_locked(project_id, name)

    async def _rename_project_locked(self, project_id: ProjectId, name: str) -> Project:
        name = validate_project_name(name)
        row = await self._require_local_project(str(project_id))
        await self._require_free_name(
            name, str(row["parent_id"]) if row["parent_id"] else None, exclude_id=str(row["id"])
        )
        now = self._clock()
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=name.strip(),
            parent_id=str(row["parent_id"]) if row["parent_id"] else None,
            archived=bool(row["archived"]),
            created_at=iso_to_dt(row["created_at"]),
            updated_at=now,
        )
        updated = await self._cache.get_project_row(str(project_id))
        if updated is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"project {project_id} vanished between write and read-back",
            )
        return row_to_project(updated)

    async def _require_acyclic_parent(self, project_id: str, parent_id: str) -> None:
        """The new parent must exist and not be the project itself or one of its descendants."""
        seen: set[str] = set()
        cursor: str | None = parent_id
        while cursor is not None and cursor not in seen:
            if cursor == project_id:
                raise ValidationError(
                    field="parent_id",
                    reason="a project cannot sit inside itself or its own sub-projects",
                )
            seen.add(cursor)
            row = await self._cache.get_project_row(cursor)
            if row is None:
                raise NotFoundError(f"project not found: {cursor}")
            cursor = str(row["parent_id"]) if row["parent_id"] else None

    async def move_project(self, project_id: ProjectId, new_parent_id: ProjectId | None) -> Project:
        async with self._project_names:
            return await self._move_project_locked(project_id, new_parent_id)

    async def _move_project_locked(
        self, project_id: ProjectId, new_parent_id: ProjectId | None
    ) -> Project:
        row = await self._require_local_project(str(project_id))
        if new_parent_id is not None:
            await self._require_acyclic_parent(str(project_id), str(new_parent_id))
        if not row["archived"]:
            await self._require_free_name(
                str(row["name"]),
                str(new_parent_id) if new_parent_id is not None else None,
                exclude_id=str(row["id"]),
            )
        now = self._clock()
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=str(row["name"]),
            parent_id=str(new_parent_id) if new_parent_id is not None else None,
            archived=bool(row["archived"]),
            created_at=iso_to_dt(row["created_at"]),
            updated_at=now,
        )
        updated = await self._cache.get_project_row(str(project_id))
        if updated is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"project {project_id} vanished between write and read-back",
            )
        return row_to_project(updated)

    async def archive_project(self, project_id: ProjectId) -> None:
        row = await self._require_local_project(str(project_id))
        await guard(
            self._cache,
            "archive_project",
            item_id=f"project:{project_id}",
            synced=False,
            is_note=False,
        )
        now = self._clock()
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=str(row["name"]),
            parent_id=str(row["parent_id"]) if row["parent_id"] else None,
            archived=True,
            created_at=iso_to_dt(row["created_at"]),
            updated_at=now,
        )

    async def unarchive_project(self, project_id: ProjectId) -> tuple[Project, bool]:
        """Restore one archived project (not its archived sub-projects).

        Under an archived or missing parent it comes back at the top level; the flag says so.
        """
        async with self._project_names:
            return await self._unarchive_project_locked(project_id)

    async def _unarchive_project_locked(self, project_id: ProjectId) -> tuple[Project, bool]:
        row = await self._require_local_project(str(project_id))
        if not row["archived"]:
            return row_to_project(row), False
        parent_id = str(row["parent_id"]) if row["parent_id"] else None
        moved_to_root = False
        if parent_id is not None:
            parent = await self._cache.get_project_row(parent_id)
            if parent is None or parent["archived"]:
                parent_id, moved_to_root = None, True
        await self._require_free_name(str(row["name"]), parent_id, exclude_id=str(row["id"]))
        await self._cache.upsert_project(
            id=str(row["id"]),
            source=LOCAL_SOURCE,
            external_id=None,
            name=str(row["name"]),
            parent_id=parent_id,
            archived=False,
            created_at=iso_to_dt(row["created_at"]),
            updated_at=self._clock(),
        )
        restored = await self._cache.get_project_row(str(project_id))
        if restored is None:
            raise AdapterError(
                backend=LOCAL_SOURCE,
                message=f"project {project_id} vanished between write and read-back",
            )
        return row_to_project(restored), moved_to_root

    async def get_project(self, project_id: ProjectId) -> Project:
        row = await self._cache.get_project_row(str(project_id))
        if row is None:
            raise NotFoundError(f"project not found: {project_id}")
        return row_to_project(row)

    async def manage_tag(
        self, action: str, name: str, new_name: str | None = None
    ) -> dict[str, Any]:
        """Rename, merge or delete a local tag. Tags used by synced items belong to the provider."""
        row = await self._cache.get_tag_by_name(name)
        if row is None and name.strip():
            row = await self._cache.get_tag_by_name(normalize_tag_name(name))
        if row is None:
            raise NotFoundError(f"tag not found: {name!r}")
        tag_id, old_name = str(row["id"]), str(row["name"])
        if await self._cache.count_synced_items_with_tag(tag_id):
            raise ValidationError(
                field="name",
                reason=f"tag {name!r} is used by synced items; change it at the source",
            )
        if action == "delete":
            await guard(
                self._cache, "delete_tag", item_id=f"tag:{tag_id}", synced=False, is_note=False
            )
            await self._cache.delete_tag(tag_id)
            await self._log_tag_change(action, tag_id, old_name, None)
            return {"action": action, "name": name}
        if not new_name or not new_name.strip():
            raise ValidationError(field="new_name", reason=f"required for action={action}")
        new_name = normalize_tag_name(new_name)
        if action == "rename" and new_name == old_name:
            # Names are stored lowercase, so a case-only rename leaves the tag as it is.
            return {"action": action, "name": name, "new_name": new_name, "changed": False}
        existing = await self._cache.get_tag_by_name(new_name)
        if action == "rename":
            if existing is not None and str(existing["id"]) != tag_id:
                raise ConflictError(f"tag {new_name!r} already exists; use action=merge")
            await self._cache.rename_tag(tag_id, new_name)
        elif action == "merge":
            if existing is None:
                raise NotFoundError(f"tag not found: {new_name!r}")
            if str(existing["id"]) == tag_id:
                raise ValidationError(field="new_name", reason="cannot merge a tag into itself")
            await self._cache.merge_tag(tag_id, str(existing["id"]))
        else:
            raise ValidationError(field="action", reason="must be rename, merge or delete")
        await self._log_tag_change(action, tag_id, old_name, new_name)
        return {"action": action, "name": name, "new_name": new_name}

    async def _log_tag_change(
        self, action: str, tag_id: str, old_name: str, new_name: str | None
    ) -> None:
        """One Activity entry for the whole tag change, not one per item that carries the tag.

        The diff names the tag before and after; tag changes are not item edits, so the review
        queue leaves them out.
        """
        actor = current_actor()
        await self._cache.record_item_change(
            item_id=f"tag:{tag_id}",
            op=f"{action}_tag",
            actor_prefix=actor.prefix if actor else "system",
            actor_label=actor.label if actor else "system",
            request_id=current_request_id(),
            by_agent=is_agent(actor),
            diff={"name": [old_name, new_name]},
        )

    async def create_tag(self, name: str) -> tuple[Tag, bool]:
        """Create an unused local tag; returns (tag, created), created False if it existed."""
        clean = normalize_tag_name(name)
        existed = await self._cache.get_tag_by_name(clean) is not None
        return await self._get_or_create_tag(clean), not existed

    # --- tag helpers ----------------------------------------------------

    async def _get_or_create_tag(self, name: str) -> Tag:
        existing = await self._cache.get_tag_by_name(name)
        if existing is not None:
            return row_to_tag(existing)
        # A concurrent writer may have created it first; the id that is stored wins.
        tag_id = await self._cache.upsert_tag(id=str(new_tag_id()), name=name)
        return row_to_tag({"id": tag_id, "name": name})

    async def _enrich(self, item: Item) -> Item:
        """Attach tag_ids from item_tags to the freshly-loaded item."""
        tag_id_list = await self._cache.get_item_tag_ids(str(item.id))
        return replace_tag_ids(item, frozenset(TagId(t) for t in tag_id_list))


__all__ = ["WritesCollaborator"]
