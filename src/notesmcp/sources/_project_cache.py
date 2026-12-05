"""Shared per-source upsert-once cache for unified ``projects`` rows.

Every remote source maps its natural project container (Azure org/project,
GitHub repo, Notion database, ...) onto a single ``projects`` row, then attaches
each synced item to it. Without a cache, every item upsert in a sync would
re-run ``get_project_by_external`` + ``upsert_project`` — pure overhead since
the owning project is stable across the loop.

``_ProjectIdCache`` owns the one-line memo + indexed-lookup-or-mint pattern that
``azure.py``, ``github.py``, and ``notion.py`` previously open-coded. It is
created once per ``SourceProvider`` instance and reused across syncs; the source
calls ``ensure(external_id=..., display_name=...)`` everywhere it previously
called its own ``_ensure_project_id`` helper.

Note: ``todoist.py`` is intentionally not a consumer — its ``_sync_projects``
mass-upserts a list of projects and rebuilds a fresh ``external_id → id`` map
per sync, which is a different pattern.
"""

from __future__ import annotations

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.ids import new_project_id


class _ProjectIdCache:
    """Per-instance memo over ``upsert_project`` keyed by external id.

    The first ``ensure(external_id=...)`` resolves an existing row via the
    UNIQUE ``(source, external_id)`` index or mints a new id, calls
    ``upsert_project`` once, and stores the resulting internal id. Subsequent
    calls with the same ``external_id`` return the cached id without touching
    the database.
    """

    __slots__ = ("_cache", "_ids", "_source")

    def __init__(self, *, cache: UnifiedCache, source: str) -> None:
        self._cache = cache
        self._source = source
        # external id -> (project id, name and archived flag last written)
        self._ids: dict[str, tuple[str, str, bool]] = {}

    async def ensure(
        self,
        *,
        external_id: str,
        display_name: str,
        archived: bool = False,
    ) -> str:
        """Upsert one project row for ``external_id`` and return its internal id.

        Idempotent across calls within the same instance: a second call with
        the same ``external_id``, name and archived flag is a dict lookup, not
        a DB round-trip; a changed name or flag is written again. The
        first call seeds from ``get_project_by_external`` so re-instantiating
        the source (or calling ``reset``) never mints a duplicate row.
        """
        cached = self._ids.get(external_id)
        if cached is not None and cached[1:] == (display_name, archived):
            return cached[0]
        existing = await self._cache.get_project_by_external(
            source=self._source, external_id=external_id
        )
        project_id = str(existing["id"]) if existing else str(new_project_id())
        await self._cache.upsert_project(
            id=project_id,
            source=self._source,
            external_id=external_id,
            name=display_name,
            archived=archived,
        )
        self._ids[external_id] = (project_id, display_name, archived)
        return project_id

    def reset(self) -> None:
        """Forget all cached ids — next ``ensure`` re-resolves via the DB."""
        self._ids.clear()


__all__ = ["_ProjectIdCache"]
