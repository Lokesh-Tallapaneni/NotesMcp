"""Steps every provider sync repeats, written once."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from typing import TYPE_CHECKING, Final, TypeVar

from notesmcp.core.errors import AdapterError, ValidationError
from notesmcp.core.ids import new_item_id

if TYPE_CHECKING:
    from notesmcp.providers.context import ProviderStore


logger = logging.getLogger(__name__)


_Page = TypeVar("_Page")

# 10,000 pages of 100 is a million rows: past that, a list is a broken cursor, not data.
MAX_PAGES: Final = 10_000


async def follow_cursor(
    fetch: Callable[[str | None], Awaitable[tuple[_Page, str | None]]],
    *,
    backend: str,
    what: str,
    max_pages: int = MAX_PAGES,
) -> AsyncIterator[_Page]:
    """Each page of a list, asking ``fetch(cursor)`` for a page and the next cursor (None: done).

    A cursor seen before, or more than ``max_pages`` pages, stops with an ``AdapterError``
    naming ``what``, instead of asking the provider for the same pages forever.
    """
    cursor: str | None = None
    seen: set[str] = set()
    for _ in range(max_pages):
        page, following = await fetch(cursor)
        yield page
        if not following:
            return
        if following in seen:
            raise AdapterError(backend=backend, message=f"{what}: the next page repeats")
        seen.add(following)
        cursor = following
    raise AdapterError(backend=backend, message=f"{what}: more than {max_pages} pages")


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


async def resolve_or_mint(
    store: ProviderStore, external_id: str, remote_key: str | None = None
) -> str:
    """The local id of a provider item, minting one the first time it is seen.

    ``remote_key`` is the provider's stable id when ``external_id`` can change (a renamed
    repository): the item is found by it and refiled under ``external_id``. Call
    ``store.set_remote_key`` after the upsert so a new item gets it too.
    """
    if remote_key:
        found = await store.resolve_remote(external_id, remote_key)
        return found if found is not None else str(new_item_id())
    existing = await store.item_by_external(external_id)
    return str(existing["id"]) if existing else str(new_item_id())


async def sync_tags(store: ProviderStore, item_id: str, names: Iterable[str]) -> None:
    """Make ``names`` the item's provider labels, creating missing tags (blank names ignored).

    Pass the full current label list: a label the provider no longer lists is unlinked, while
    tags the user added locally stay.
    """
    tag_ids: set[str] = set()
    for raw in names:
        name = raw.strip()
        if name:
            tag_ids.add(await store.upsert_tag(name))
    await store.reconcile_tags(item_id, tag_ids)
