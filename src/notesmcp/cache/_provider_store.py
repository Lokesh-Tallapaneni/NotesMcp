"""The cache as one provider sees it (``providers.context.ProviderStore``), bound to its source.

Every write fills in the source (and the relation origin), every read filters by it, and
checkpoint keys get the ``<source>:`` prefix ``clear_sync_checkpoints`` already looks for. An
item id handed in must name one of this source's items; ids this store has already returned are
remembered, so a sync does not pay one more query per item for the check.

A sync run does not take the source's write lock, so a person's write can land while it runs.
The writer marks the item held (``hold``) and the run leaves it alone: its row, tags, relations
and the deletion sweeps, since the run may have read the item before the write. The next run
brings in the source's copy.

The store also records what each write changed (``core.sync_changes``): a change-log row in the
same transaction as the write, for History and webhooks, and a summary the aggregator takes after
a sync and hands to the sync hooks.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import new_item_id, new_tag_id
from notesmcp.core.models import LinkType
from notesmcp.core.sync_changes import (
    SOURCE_ACTOR_PREFIX,
    SYNC_DELETE,
    SyncChangeRecorder,
    SyncChanges,
    sync_log_entry,
)
from notesmcp.registry import lookup as registry

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)


class SourceStore:
    """``UnifiedCache`` narrowed to the rows of one source."""

    __slots__ = ("_cache", "_changes", "_held", "_name", "_own", "_run_open")

    def __init__(self, cache: UnifiedCache, name: str) -> None:
        if not name:
            raise ValidationError(field="source", reason="must not be empty")
        self._cache = cache
        self._name = name
        self._own: set[str] = set()
        self._changes = SyncChangeRecorder()
        # Items a person wrote during the current run, id to external id; empty between runs.
        self._held: dict[str, str] = {}
        self._run_open = False

    @property
    def name(self) -> str:
        return self._name

    def begin_run(self) -> None:
        """A sync run of this source starts: writes from now on are held from it."""
        self._held.clear()
        self._run_open = True

    def end_run(self) -> None:
        self._held.clear()
        self._run_open = False

    def hold(self, item_id: str, external_id: str | None) -> None:
        """A person writes this item: the run going on now leaves it alone (no-op between runs)."""
        if self._run_open:
            self._held[item_id] = external_id or ""

    def _held_id(self, item_id: str, external_id: str | None = None) -> str | None:
        if item_id in self._held:
            found: str | None = item_id
        else:
            held_by_external = {ext: held for held, ext in self._held.items() if ext}
            found = held_by_external.get(str(external_id)) if external_id else None
        if found is not None:
            logger.debug("sync_left_held_item", extra={"source": self._name, "item_id": found})
        return found

    def _remember(self, row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is not None:
            self._own.add(str(row["id"]))
        return row

    async def _check_own(self, item_id: str) -> None:
        if item_id in self._own:
            return
        row = await self._cache.get_item_row(item_id)
        if row is None or row["source"] != self._name:
            raise ValidationError(field="item_id", reason=f"not an item of {self._name}")
        self._own.add(item_id)

    async def item_by_external(self, external_id: str) -> dict[str, Any] | None:
        return self._remember(
            await self._cache.get_item_by_external(source=self._name, external_id=external_id)
        )

    async def resolve_remote(self, external_id: str, remote_key: str) -> str | None:
        """The item keyed ``remote_key``, refiled under ``external_id`` if that moved; or None."""
        item_id = await self._cache.resolve_remote_item(
            source=self._name, external_id=external_id, remote_key=remote_key
        )
        if item_id is not None:
            self._own.add(item_id)
        return item_id

    async def set_remote_key(self, item_id: str, remote_key: str) -> None:
        if self._held_id(item_id):
            return
        await self._check_own(item_id)
        await self._cache.set_remote_key(source=self._name, item_id=item_id, remote_key=remote_key)

    async def upsert_item(self, **fields: Any) -> str:
        fields.setdefault("id", str(new_item_id()))
        held = self._held_id(str(fields["id"]), fields.get("external_id"))
        if held is not None:
            self._own.add(held)
            return held
        # The item and its change-log row land together, so a sync stopped halfway loses neither.
        async with self._cache.transaction():
            stored = await self._cache.upsert_item_tracking(**{**fields, "source": self._name})
            item_id = stored.item_id
            # An assignee this server set stands in only until the source reports the item again.
            await self._cache.set_assignee(item_id, None)
            entry = sync_log_entry(stored.before, stored.after, str(fields.get("title", "")))
            if entry is not None:
                await self._log([(item_id, *entry)])
        self._own.add(item_id)
        if stored.before is None or stored.before["is_placeholder"]:
            self._changes.created(
                item_id,
                done=bool(fields.get("done")),
                assigned=bool(fields.get("assigned_to_me")),
            )
        elif stored.after is not None:
            self._changes.updated(item_id, stored.before, stored.after)
        return item_id

    def take_changes(self) -> SyncChanges:
        """What this source's writes changed since the last call."""
        return self._changes.take()

    async def find_items(self, **filters: Any) -> list[dict[str, Any]]:
        rows = await self._cache.find_item_rows(**{**filters, "source": self._name})
        self._own.update(str(r["id"]) for r in rows)
        return rows

    async def count_items(self, **filters: Any) -> int:
        return await self._cache.count_items(**{**filters, "source": self._name})

    async def project_by_external(self, external_id: str) -> dict[str, Any] | None:
        return await self._cache.get_project_by_external(source=self._name, external_id=external_id)

    async def upsert_project(self, **fields: Any) -> None:
        await self._cache.upsert_project(**{**fields, "source": self._name})

    async def list_projects(self) -> list[dict[str, Any]]:
        return await self._cache.list_project_rows(source=self._name)

    async def upsert_tag(self, name: str) -> str:
        return await self._cache.upsert_tag(id=str(new_tag_id()), name=name)

    async def reconcile_tags(self, item_id: str, tag_ids: set[str]) -> None:
        if self._held_id(item_id):
            return
        await self._check_own(item_id)
        await self._cache.reconcile_provider_tags(item_id=item_id, tag_ids=tag_ids)

    async def set_parent(self, item_id: str, parent_id: str | None) -> bool:
        if self._held_id(item_id):
            return False
        await self._check_own(item_id)
        if parent_id is not None:
            await self._check_own(parent_id)
        return await self._cache.set_item_parent(item_id=item_id, parent_id=parent_id)

    async def replace_dependencies(
        self,
        item_id: str,
        *,
        blocker_ids: frozenset[str] | None,
        blocked_ids: frozenset[str] | None,
    ) -> None:
        if self._held_id(item_id):
            return
        await self._check_own(item_id)
        await self._cache.replace_origin_dependencies(
            item_id=item_id, blocker_ids=blocker_ids, blocked_ids=blocked_ids, origin=self._name
        )

    async def replace_links(
        self, item_id: str, links: frozenset[tuple[str, LinkType]], *, now: datetime
    ) -> None:
        if self._held_id(item_id):
            return
        await self._check_own(item_id)
        await self._cache.replace_origin_links(
            from_item_id=item_id, links=links, origin=self._name, now=now
        )

    async def ensure_placeholder(
        self, external_id: str, *, title: str, external_url: str | None
    ) -> str:
        item_id = await self._cache.ensure_placeholder(
            id=str(new_item_id()),
            source=self._name,
            external_id=external_id,
            title=title,
            external_url=external_url,
        )
        self._own.add(item_id)
        return item_id

    async def remove_missing_upstream(self, present_external_ids: Iterable[str]) -> list[str]:
        """Remove this source's items not in ``present_external_ids``; returns their ids.

        Call only after a sync that listed everything the source holds: in an incremental one
        a missing item is just unchanged.
        """
        async with self._cache.transaction():
            gone, files = await self._cache.remove_items_missing_upstream(
                source=self._name,
                present_external_ids={str(i) for i in present_external_ids}
                | {ext for ext in self._held.values() if ext},
            )
            await self._log([(item_id, SYNC_DELETE, None) for item_id in gone])
        return await self._forget(gone, files)

    async def remove_by_external_id(self, external_ids: Iterable[str]) -> list[str]:
        """Remove the items the source reported as deleted; returns their ids."""
        async with self._cache.transaction():
            gone, files = await self._cache.remove_items_by_external_id(
                source=self._name,
                external_ids={str(i) for i in external_ids} - set(self._held.values()),
            )
            await self._log([(item_id, SYNC_DELETE, None) for item_id in gone])
        return await self._forget(gone, files)

    async def _log(self, changes: list[tuple[str, str, dict[str, Any] | None]]) -> None:
        # Inside the write that made them; the sync tells open pages once, when it has finished.
        await self._cache.record_changes(
            actor_prefix=f"{SOURCE_ACTOR_PREFIX}{self._name}",
            actor_label=registry.title_of(self._name),
            changes=changes,
        )

    async def _forget(self, gone: list[str], files: list[str]) -> list[str]:
        self._own.difference_update(gone)
        self._changes.deleted(gone)
        await self._cache.delete_attachment_files(files)
        if gone:
            logger.info("items_deleted_upstream", extra={"source": self._name, "count": len(gone)})
        return gone

    def _key(self, key: str) -> str:
        return f"{self._name}:{key}" if key else self._name

    async def checkpoint(self, key: str) -> str | None:
        return await self._cache.get_sync_checkpoint(self._key(key))

    async def set_checkpoint(self, key: str, value: str) -> None:
        await self._cache.set_sync_checkpoint(self._key(key), value)

    async def clear_checkpoints(self) -> None:
        await self._cache.clear_sync_checkpoints(self._name)

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        async with self._cache.transaction():
            yield


__all__ = ["SourceStore"]
