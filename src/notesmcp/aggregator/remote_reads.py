"""Live reads from provider APIs: an item's comment thread and search for unsynced items.

Unlike every other read these call a provider, so they can fail when it is down; nothing here
writes the cache.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from notesmcp.aggregator._stub import is_unconfigured
from notesmcp.aggregator.caller_cache import CallerCache
from notesmcp.aggregator.remote_search import RemoteSearchResult, remote_search
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.clock import Clock
from notesmcp.core.errors import NotConfiguredError, NotFoundError, ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.core.models import is_local
from notesmcp.providers.contract import Comment, CommentReadableSource, SourceProvider, searchable
from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability


class RemoteReads(CallerCache):
    """Comments and remote search, asked of the provider each time."""

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        sources: Mapping[str, SourceProvider],
        settings: Settings,
        clock: Clock,
    ) -> None:
        self._base_cache = cache
        self._sources = sources
        self._settings = settings
        self._clock = clock

    async def comments(self, item_id: ItemId, *, limit: int = 50) -> list[Comment]:
        """The provider's comment thread for one item; local items have none."""
        row = await self._cache.get_item_row(str(item_id))
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        source = str(row["source"])
        if is_local(source):
            return []
        provider = self._sources.get(source)
        if provider is None or is_unconfigured(provider):
            raise NotConfiguredError(source)
        if not lookup.has_capability(source, Capability.COMMENT_READ) or not isinstance(
            provider, CommentReadableSource
        ):
            raise ValidationError(field="source", reason=f"{source} does not support comments")
        found: list[Comment] = await provider.list_comments(
            external_id=str(row["external_id"]),
            external_url=str(row.get("external_url") or "") or None,
            limit=limit,
        )
        return found

    async def remote_search(
        self,
        text: str,
        *,
        limit: int = 10,
        timeout_secs: float = 2.5,
        only: Iterable[str] | None = None,
    ) -> RemoteSearchResult:
        """Search provider APIs live for matches that were never synced (see remote_search.py)."""
        return await remote_search(
            self._sources,
            self._cache,
            self._settings,
            text,
            limit=limit,
            timeout_secs=timeout_secs,
            only=only,
            clock=self._clock,
        )

    def has_remote_search(self) -> bool:
        return any(searchable(s, name) for name, s in self._sources.items())


__all__ = ["RemoteReads"]
