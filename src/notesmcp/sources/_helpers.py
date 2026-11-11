"""Steps every provider sync repeats, written once."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from notesmcp.core.ids import new_item_id, new_tag_id

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


async def resolve_or_mint(cache: UnifiedCache, *, source: str, external_id: str) -> str:
    """The local id of a provider item, minting one the first time it is seen."""
    existing = await cache.get_item_by_external(source=source, external_id=external_id)
    return str(existing["id"]) if existing else str(new_item_id())


async def sync_tags(cache: UnifiedCache, item_id: str, names: Iterable[str]) -> None:
    """Attach tags by name to an item, creating any that do not exist (blank names ignored)."""
    for raw in names:
        name = raw.strip()
        if not name:
            continue
        existing = await cache.get_tag_by_name(name)
        tag_id = str(existing["id"]) if existing else str(new_tag_id())
        await cache.upsert_tag(id=tag_id, name=name)
        await cache.add_item_tag(item_id=item_id, tag_id=tag_id)
