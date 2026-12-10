"""The shared cache as the current caller may see it: narrowed to a fenced key's projects."""

from __future__ import annotations

from notesmcp.cache.unified import UnifiedCache
from notesmcp.security.scope import current_actor


def caller_cache(cache: UnifiedCache) -> UnifiedCache:
    """``cache`` fenced to the current caller's projects, or ``cache`` itself for anyone else."""
    actor = current_actor()
    if actor is None or actor.fence is None:
        return cache
    return cache.get_fenced_copy(actor.fence)


class CallerCache:
    """Gives a collaborator ``_cache``, resolved on every use so a fenced caller gets its copy."""

    _base_cache: UnifiedCache

    @property
    def _cache(self) -> UnifiedCache:
        return caller_cache(self._base_cache)


__all__ = ["CallerCache", "caller_cache"]
