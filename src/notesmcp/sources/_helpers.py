"""Steps every provider sync repeats, written once."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import TYPE_CHECKING

from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import new_item_id, new_tag_id

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


logger = logging.getLogger(__name__)


LabelReader = Callable[[str], Awaitable[list[str]]]
LabelWriter = Callable[[str, list[str]], Awaitable[None]]


class RemoteLabelEditor:
    """Add or remove one label on a remote item whose API only replaces the whole label list.

    The read-modify-write runs under one lock, so two concurrent edits cannot lose a label.
    Adding a present label and removing an absent one are no-ops.
    """

    def __init__(
        self,
        *,
        read: LabelReader,
        write: LabelWriter,
        ensure_open: Callable[[], Awaitable[None]],
        validate: Callable[[str], None] | None = None,
    ) -> None:
        self._read = read
        self._write = write
        self._ensure_open = ensure_open
        self._validate = validate
        self._lock = asyncio.Lock()

    def _clean(self, label: str) -> str:
        name = (label or "").strip()
        if not name:
            raise ValidationError(field="label", reason="label must not be empty")
        if self._validate is not None:
            self._validate(name)
        return name

    async def add(self, external_id: str, label: str) -> None:
        """Append ``label`` to the remote item's labels."""
        name = self._clean(label)
        await self._ensure_open()
        async with self._lock:
            labels = await self._read(external_id)
            if name not in labels:
                await self._write(external_id, [*labels, name])

    async def remove(self, external_id: str, label: str) -> None:
        """Drop ``label`` from the remote item's labels."""
        name = self._clean(label)
        await self._ensure_open()
        async with self._lock:
            labels = await self._read(external_id)
            if name in labels:
                await self._write(external_id, [x for x in labels if x != name])


def is_assigned_to_me(identity: str | None, assignees: Iterable[str | None]) -> bool:
    """Whether any assignee is the signed-in identity, compared without regard to case or padding.

    Every provider decides "assigned to me" through this one comparison.
    """
    me = (identity or "").strip().casefold()
    return bool(me) and any((a or "").strip().casefold() == me for a in assignees)


async def resolve_or_mint(cache: UnifiedCache, *, source: str, external_id: str) -> str:
    """The local id of a provider item, minting one the first time it is seen."""
    existing = await cache.get_item_by_external(source=source, external_id=external_id)
    return str(existing["id"]) if existing else str(new_item_id())


async def sync_tags(cache: UnifiedCache, item_id: str, names: Iterable[str]) -> None:
    """Make ``names`` the item's provider labels, creating missing tags (blank names ignored).

    Pass the full current label list: a label the provider no longer lists is unlinked, while
    tags the user added locally stay.
    """
    tag_ids: set[str] = set()
    for raw in names:
        name = raw.strip()
        if not name:
            continue
        existing = await cache.get_tag_by_name(name)
        tag_id = str(existing["id"]) if existing else str(new_tag_id())
        await cache.upsert_tag(id=tag_id, name=name)
        tag_ids.add(tag_id)
    await cache.reconcile_provider_tags(item_id=item_id, tag_ids=tag_ids)


async def remove_deleted_upstream(
    cache: UnifiedCache, *, source: str, present_external_ids: Iterable[str]
) -> int:
    """Remove cached items the source no longer lists; returns how many went.

    Call only after a sync that listed everything the source holds, never an incremental one:
    there a missing item is just unchanged.
    """
    gone, files = await cache.remove_items_missing_upstream(
        source=source, present_external_ids={str(i) for i in present_external_ids}
    )
    await delete_attachment_files(cache, files)
    if gone:
        logger.info("items_deleted_upstream", extra={"source": source, "count": len(gone)})
    return len(gone)


async def remove_reported_deleted(
    cache: UnifiedCache, *, source: str, external_ids: Iterable[str]
) -> int:
    """Remove cached items the source itself reported as deleted; returns how many went."""
    gone, files = await cache.remove_items_by_external_id(
        source=source, external_ids={str(i) for i in external_ids}
    )
    await delete_attachment_files(cache, files)
    if gone:
        logger.info("items_deleted_upstream", extra={"source": source, "count": len(gone)})
    return len(gone)


async def delete_attachment_files(cache: UnifiedCache, names: Iterable[str]) -> None:
    """Delete the stored files of attachments whose items were removed."""
    names = list(names)
    base = cache.attachments_path
    if base is None:
        if names:
            logger.warning("attachment_files_left", extra={"count": len(names)})
        return
    for name in names:
        await asyncio.to_thread((base / name).unlink, missing_ok=True)
