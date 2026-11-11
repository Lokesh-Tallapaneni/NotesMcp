"""Shared writer for provider-owned relationships (parent, blockers, links).

Sources translate their payload into ``RelationRefs``; this module resolves each reference to a
local item (creating a placeholder when the upstream item has not synced yet) and replaces only
the edges the source owns, so hand-made edges survive every re-sync.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import LinkType

logger = logging.getLogger(__name__)

__all__ = ["ItemRef", "RelationRefs", "apply_relations"]


@dataclass(slots=True, frozen=True)
class ItemRef:
    """An upstream item referenced from another item's payload."""

    external_id: str
    title: str
    url: str | None = None


@dataclass(slots=True, frozen=True)
class RelationRefs:
    """Everything a payload says about how an item relates to others."""

    parent: ItemRef | None = None
    # False when the source has no hierarchy field, so a hand-set parent is left alone.
    parent_known: bool = True
    # None means the payload did not say (leave stored edges alone); empty means "none".
    blocked_by: frozenset[ItemRef] | None = field(default_factory=frozenset)
    blocks: frozenset[ItemRef] | None = field(default_factory=frozenset)
    links: frozenset[tuple[ItemRef, LinkType]] = field(default_factory=frozenset)


async def apply_relations(
    cache: UnifiedCache, *, source: str, item_id: str, refs: RelationRefs
) -> None:
    """Persist ``refs`` for ``item_id``; the source owns parent and its own edges."""

    async def resolve(ref: ItemRef) -> str:
        return await cache.ensure_placeholder(
            id=str(new_item_id()),
            source=source,
            external_id=ref.external_id,
            title=ref.title,
            external_url=ref.url,
        )

    if refs.parent_known:
        parent_id = await resolve(refs.parent) if refs.parent else None
        if parent_id == item_id:
            logger.warning(
                "provider_self_parent_ignored", extra={"source": source, "item_id": item_id}
            )
            parent_id = None
        await cache.set_item_parent(item_id=item_id, parent_id=parent_id)

    blocker_ids = (
        None if refs.blocked_by is None else frozenset([await resolve(r) for r in refs.blocked_by])
    )
    blocked_ids = (
        None if refs.blocks is None else frozenset([await resolve(r) for r in refs.blocks])
    )
    await cache.replace_origin_dependencies(
        item_id=item_id,
        blocker_ids=None if blocker_ids is None else blocker_ids - {item_id},
        blocked_ids=None if blocked_ids is None else blocked_ids - {item_id},
        origin=source,
    )
    links = frozenset([(await resolve(ref), kind) for ref, kind in refs.links])
    await cache.replace_origin_links(
        from_item_id=item_id, links=links, origin=source, now=datetime.now(UTC)
    )
