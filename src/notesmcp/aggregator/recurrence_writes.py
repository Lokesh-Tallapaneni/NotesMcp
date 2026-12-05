"""The follow-up a repeating task creates when it is completed, and taking it back."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime, tzinfo
from typing import TYPE_CHECKING

from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item
from notesmcp.core.recurrence import next_due, parse_rule

if TYPE_CHECKING:
    from notesmcp.aggregator.locks import LockRegistry
    from notesmcp.cache.unified import UnifiedCache


class RecurrenceWrites:
    """Repeating-task follow-ups, mixed into ``WritesCollaborator`` (its cache, clock and zone)."""

    _cache: UnifiedCache
    _clock: Callable[[], datetime]
    _zone: tzinfo
    _spawn_locks: LockRegistry

    if TYPE_CHECKING:  # the item writes a follow-up goes through, provided by the collaborator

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
        ) -> Item: ...

        async def archive_item(
            self, item_id: ItemId, *, expected_updated_at: datetime | None = None
        ) -> None: ...

    async def _spawn_next_occurrence(self, done: Item) -> None:
        """Completing a repeating task creates the next one, due at the next occurrence."""
        key = str(done.id)
        async with self._spawn_locks[key]:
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

    async def _withdraw_next_occurrence(self, item_id: ItemId, follow_up: str | None) -> None:
        """Reopening a repeating task takes back the follow-up found before the guard."""
        if follow_up is not None:
            await self.archive_item(ItemId(follow_up))
        await self._cache.clear_spawn(str(item_id))

    async def _open_follow_up(self, item_id: ItemId) -> str | None:
        """The follow-up a completion created, while it is still open."""
        follow_up = await self._cache.get_spawn(str(item_id))
        if follow_up is None:
            return None
        row = await self._cache.get_item_row(follow_up)
        if row is None or bool(row["done"]) or bool(row["archived"]):
            return None
        return follow_up
