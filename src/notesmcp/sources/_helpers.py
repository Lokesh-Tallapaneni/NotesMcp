"""Steps every provider sync repeats, written once."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterable
from typing import TYPE_CHECKING

from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import new_item_id, new_tag_id

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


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
