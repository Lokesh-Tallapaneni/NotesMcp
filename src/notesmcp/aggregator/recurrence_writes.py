"""The follow-up a repeating task creates when it is completed, and taking it back."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, tzinfo
from typing import TYPE_CHECKING, Any

from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import LOCAL_SOURCE, Item
from notesmcp.core.recurrence import next_due, parse_rule

if TYPE_CHECKING:
    from notesmcp.aggregator.locks import KeyedLocks
    from notesmcp.cache.unified import UnifiedCache


logger = logging.getLogger(__name__)


class RecurrenceWrites:
    """Repeating-task follow-ups, mixed into ``WritesCollaborator`` (its cache, clock and zone)."""

    _cache: UnifiedCache
    _clock: Callable[[], datetime]
    _zone: tzinfo
    _spawn_locks: KeyedLocks
    follow_up_failures: int

    if TYPE_CHECKING:  # the item writes a follow-up goes through, provided by the collaborator

        async def _store_new_item(
            self,
            *,
            title: str | None,
            body: str | None,
            project_id: ProjectId | None,
            tags: Iterable[str],
            is_task: bool,
            due_at: datetime | None,
            snoozed_until: datetime | None,
        ) -> Item: ...

        async def _body_changed(self, item_id: str, body: str, *, op: str, source: str) -> None: ...

        async def _ensure_priority(self, item_id: str, level: str | None) -> None: ...

        async def archive_item(
            self, item_id: ItemId, *, expected_updated_at: datetime | None = None
        ) -> None: ...

    async def _spawn_next_occurrence(self, done: Item) -> None:
        """Completing a repeating task creates the next one, due at the next occurrence.

        The completion is already stored, so a failure here is logged, not raised: the caller
        sees the task done, and completing it again retries the follow-up (it is idempotent).
        Each failure is counted for ``/metrics``, since the series has stopped until then.
        """
        try:
            await self._spawn_follow_up(done)
        except Exception:
            self.follow_up_failures += 1
            logger.exception("recurrence_spawn_failed", extra={"item_id": str(done.id)})

    async def _spawn_follow_up(self, done: Item) -> None:
        key = str(done.id)
        async with self._spawn_locks.holding(key):
            rule_text = (await self._cache.get_recurrences([key])).get(key)
            if rule_text is None or await self._cache.get_spawn(key) is not None:
                return
            rule = parse_rule(rule_text)
            now = self._clock()
            due = next_due(rule, done.due_at or now, after=now, zone=self._zone)
            tags = (await self._cache.get_tag_names_for_items([key])).get(key, [])
            priority = (await self._cache.get_priorities([key])).get(key)
            # One transaction: a follow-up never exists without its rule and spawn record, so a
            # retry after a failure cannot make a second copy. The body hooks run after it, so a
            # slow hook holds no other write.
            async with self._cache.transaction():
                # Internal create: the person's guards already allowed the completion asking for it.
                follow_up = await self._store_new_item(
                    title=done.title,
                    body=done.body,
                    project_id=done.project_id,
                    tags=tags,
                    is_task=True,
                    due_at=due,
                    snoozed_until=None,
                )
                await self._ensure_priority(str(follow_up.id), priority)
                await self._cache.set_recurrence(str(follow_up.id), rule.key())
                await self._cache.record_spawn(key, str(follow_up.id))
            await self._body_changed(
                str(follow_up.id), follow_up.body, op="add_item", source=LOCAL_SOURCE
            )

    async def _withdraw_next_occurrence(self, item_id: ItemId, follow_up: str | None) -> None:
        """Reopening a repeating task takes back the follow-up found before the guard."""
        if follow_up is not None:
            await self.archive_item(ItemId(follow_up))
        await self._cache.clear_spawn(str(item_id))

    async def _open_follow_up(self, item_id: ItemId) -> str | None:
        """The follow-up a completion created, while it is still open."""
        row = await self._open_follow_up_row(item_id)
        return str(row["id"]) if row is not None else None

    async def next_copy_due(self, item_id: ItemId) -> str | None:
        """When the open copy a completed repeating task made is due (ISO), else ``None``."""
        row = await self._open_follow_up_row(item_id)
        return str(row["due_at"]) if row is not None and row["due_at"] else None

    async def _open_follow_up_row(self, item_id: ItemId) -> Mapping[str, Any] | None:
        follow_up = await self._cache.get_spawn(str(item_id))
        if follow_up is None:
            return None
        row = await self._cache.get_item_row(follow_up)
        if row is None or bool(row["done"]) or bool(row["archived"]):
            return None
        return row
