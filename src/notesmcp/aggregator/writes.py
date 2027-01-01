"""The write collaborator: every item, project, tag and link mutation, one mixin per kind."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta, tzinfo
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator._change_log import (
    _record_change,
    _record_refusal,
    _snapshot_before,
)
from notesmcp.aggregator.catalog_writes import CatalogWrites
from notesmcp.aggregator.link_writes import LinkWrites
from notesmcp.aggregator.locks import KeyedLocks, LockRegistry
from notesmcp.aggregator.overlay_writes import OverlayWrites
from notesmcp.aggregator.recurrence_writes import RepeatFollowUps
from notesmcp.aggregator.review_writes import ReviewWrites
from notesmcp.core.clock import Clock
from notesmcp.core.ids import ItemId
from notesmcp.hooks.contract import BodyChanged
from notesmcp.providers.contract import SourceProvider
from notesmcp.security.scope import guard_methods, require_key_checked_in

if TYPE_CHECKING:
    from notesmcp.aggregator.people import PeopleCollaborator
    from notesmcp.aggregator.sync import SyncCollaborator
    from notesmcp.cache.unified import UnifiedCache
from notesmcp.aggregator.item_writes import ItemWrites
from notesmcp.aggregator.provider_writes import ProviderWrites
from notesmcp.aggregator.state_writes import StateWrites


@asynccontextmanager
async def _whole_write(self: Any) -> AsyncIterator[None]:
    """One write with its change-log record, which a database handoff waits for or refuses.

    Its key must have been checked since the database last changed hands here; while the write
    is claimed, it cannot change hands again.
    """
    cache = self._cache
    async with cache.claim_write():
        require_key_checked_in(cache.get_ownership_epoch())
        yield


@guard_methods(
    needed="write",
    read_only=frozenset({"list_links", "get_project", "title_warnings", "wikilink_warnings"}),
    skip=frozenset({"refresh_wikilinks"}),
    after=_record_change,
    before=_snapshot_before,
    on_refused=_record_refusal,
    around=_whole_write,
    # A read the bulk run makes after a write; it must not be refused as a new write.
    outside_around=frozenset({"next_copy_due"}),
)
class WritesCollaborator(
    ItemWrites,
    StateWrites,
    ProviderWrites,
    CatalogWrites,
    LinkWrites,
    ReviewWrites,
    OverlayWrites,
):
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
        people: PeopleCollaborator,
        idempotency_ttl: timedelta,
        body_hooks: Callable[[BodyChanged], Awaitable[None]],
    ) -> None:
        self._base_cache = cache
        self._sources = sources
        self._clock = clock
        self._zone = zone
        self._locks = locks
        self._sync = sync
        self._people = people
        self._idempotency_ttl = idempotency_ttl
        self._body_hooks = body_hooks
        # Checking a project name and writing it must not interleave with another such pair.
        self._project_names = asyncio.Lock()
        self._keyed_runs = KeyedLocks()
        self._review_lock = asyncio.Lock()
        self._follow_ups = RepeatFollowUps(
            cache=cache,
            clock=clock,
            zone=zone,
            store_new_item=self._store_new_item,
            ensure_priority=self._ensure_priority,
            body_changed=self._body_changed,
            archive_item=self.archive_item,
        )

    @property
    def follow_up_failures(self) -> int:
        """Repeating-task follow-ups that failed to be created (``/metrics``)."""
        return self._follow_ups.failures

    async def next_copy_due(self, item_id: ItemId) -> str | None:
        """When the open copy a completed repeating task made is due (ISO), else ``None``."""
        return await self._follow_ups.next_copy_due(item_id)


__all__ = ["WritesCollaborator"]
