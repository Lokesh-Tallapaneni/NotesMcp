"""Cross-source links and wikilinks."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator.caller_cache import CallerCache
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.models import DEFAULT_LINK_TYPE, LinkType
from notesmcp.core.wikilinks import extract_wikilink_titles

logger = logging.getLogger(__name__)

WIKILINK_ORIGIN = "wikilink"


def _coerce_link_type(value: LinkType | str) -> LinkType:
    """Accept either a LinkType member or its string value; raise ValidationError on miss."""
    if isinstance(value, LinkType):
        return value
    try:
        return LinkType(value)
    except ValueError as e:
        raise ValidationError(field="link_type", reason=f"unknown link_type: {value!r}") from e


if TYPE_CHECKING:
    pass


class LinkWrites(CallerCache):
    """Links and wikilinks, mixed into ``WritesCollaborator`` (its cache, clock and locks)."""

    _clock: Callable[[], datetime]

    async def _wikilink_titles(self, body: str) -> list[str]:
        # Markdown parsing is CPU-bound and grows with the note, so it runs off the event loop.
        return await asyncio.to_thread(extract_wikilink_titles, body)

    async def _wikilink_matches(self, body: str) -> dict[str, list[str]]:
        titles = await self._wikilink_titles(body)
        return await self._cache.find_item_ids_by_title(titles) if titles else {}

    async def refresh_wikilinks(self, item_id: str, body: str) -> None:
        """Record ``[[Title]]`` mentions as ``references`` links owned by the wikilink origin.

        Kept only while ``body`` is still the item's: hooks run after the commit and outside the
        writer, so an earlier edit's slow parse can finish after a later one's, and the later
        edit's hook stores the links of the body that stands.

        A fenced caller matches only what it can see, so a stored link to an item hidden from it
        stays while ``body`` still names that item's title.
        """
        matches = await self._wikilink_matches(body)
        hidden = await self._hidden_wikilink_ids(body, matches)
        targets = frozenset(
            (ids[0], LinkType.REFERENCES)
            for ids in matches.values()
            if len(ids) == 1 and ids[0] != item_id
        )
        async with self._cache.transaction():
            row = await self._cache.get_item_row(item_id)
            if row is None or str(row["body"] or "") != body:
                return
            await self._cache.replace_origin_links(
                from_item_id=item_id,
                links=targets,
                origin=WIKILINK_ORIGIN,
                now=self._clock(),
                keep=hidden,
            )

    async def _hidden_wikilink_ids(self, body: str, seen: dict[str, list[str]]) -> frozenset[str]:
        """Items ``body`` names that the caller's fence hides; never told to the caller."""
        if self._cache is self._base_cache:
            return frozenset()
        titles = await self._wikilink_titles(body)
        everything = await self._base_cache.find_item_ids_by_title(titles) if titles else {}
        visible = {item for ids in seen.values() for item in ids}
        return frozenset(item for ids in everything.values() for item in ids) - visible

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
                    "(rename one, or link by id with create_link)"
                )
        return warnings

    async def link_items(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType | str = DEFAULT_LINK_TYPE,
    ) -> bool:
        """Create a semantic link between two items in any source; False when it already existed.

        Self-links raise ValidationError. Both items must exist. Idempotent.
        """
        if from_item_id == to_item_id:
            raise ValidationError(field="to_item_id", reason="cannot link an item to itself")
        kind = _coerce_link_type(link_type)
        if await self._cache.get_item_row(from_item_id) is None:
            raise NotFoundError(f"item not found: {from_item_id}")
        if await self._cache.get_item_row(to_item_id) is None:
            raise NotFoundError(f"item not found: {to_item_id}")
        return await self._cache.add_link(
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
        """All links touching `item_id`, with the other item's title, source, kind and state."""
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
                    **_kind_of(other),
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
                    **_kind_of(other),
                }
            )
        return {"outgoing": outgoing, "incoming": incoming}


def _kind_of(other: Any) -> dict[str, bool | None]:
    """Whether the other end is a task and done; both unknown when it is gone."""
    if other is None:
        return {"item_is_task": None, "item_done": None}
    return {"item_is_task": bool(other["is_task"]), "item_done": bool(other["done"])}
