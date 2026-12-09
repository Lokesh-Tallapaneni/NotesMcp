"""Who can be assigned or @mentioned in each project: fetched from sources, kept in the cache."""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.aggregator.caller_cache import CallerCache
from notesmcp.cache import StoredPerson
from notesmcp.core.clock import Clock, utc_now
from notesmcp.core.errors import NotFoundError
from notesmcp.core.models import is_local
from notesmcp.providers.contract import people_capable
from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.providers.contract import SourceProvider

logger = logging.getLogger(__name__)

REFRESH_JOB = "people_refresh"
# A sync refreshes a project's people at most this often; an assignee missing from the list is
# still looked up at once, so a new collaborator never waits for it.
REFRESH_EVERY = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class ProjectPeople:
    """The people an item's assignee picker and @ picker offer, and whether it can assign."""

    project_id: str | None
    source: str
    people: list[StoredPerson]
    can_assign: bool
    note: str | None


class PeopleCollaborator(CallerCache):
    """Refreshes each synced project's people after a sync and answers who an item can name."""

    def __init__(
        self,
        *,
        cache: UnifiedCache,
        sources: dict[str, SourceProvider],
        clock: Clock = utc_now,
    ) -> None:
        self._base_cache = cache
        self._sources = sources
        self._clock = clock
        self.failures: Counter[str] = Counter()
        # When each project's people were last asked for, answered or not (this process only).
        self._asked: dict[str, datetime] = {}

    async def refresh_source(self, source: str) -> None:
        """Fetch the people of each active project of ``source``; a failed one keeps its list."""
        provider = self._sources.get(source)
        if not people_capable(provider, source):
            return
        now = self._clock()
        for row in await self._cache.list_project_rows(source=source):
            if row.get("archived") or not row.get("external_id"):
                continue
            asked = self._asked.get(str(row["id"]))
            if asked is not None and now - asked < REFRESH_EVERY:
                continue
            await self._refresh_project(source, row)

    async def ensure_fresh(self, project_id: str) -> None:
        """Fetch a synced project's people when none are stored and none were asked for yet.

        A project that answered nobody (unshared, or no access to users) is not asked again on
        every page view; the next sync asks.
        """
        if project_id in self._asked:
            return
        row = await self._cache.get_project_row(project_id)
        if row is None or is_local(str(row["source"])) or not row.get("external_id"):
            return
        stored = await self._cache.list_project_people(project_id)
        if not any(p.origin == "source" for p in stored):
            await self._refresh_project(str(row["source"]), row)

    async def refresh_project(self, project_id: str) -> None:
        """Fetch one synced project's people now (an assignee the stored list does not have)."""
        row = await self._cache.get_project_row(project_id)
        if row is not None and not is_local(str(row["source"])) and row.get("external_id"):
            await self._refresh_project(str(row["source"]), row)

    async def _refresh_project(self, source: str, row: dict[str, Any]) -> None:
        provider = self._sources.get(source)
        if not people_capable(provider, source):
            return
        project_id = str(row["id"])
        self._asked[project_id] = self._clock()
        try:
            listed = await provider.list_people(project_external_id=str(row["external_id"]))
        except Exception:
            # One project's failure must not stop the others or the sync; its last list stays.
            logger.exception(
                "people_refresh_failed", extra={"source": source, "project_id": project_id}
            )
            self.failures[REFRESH_JOB] += 1
            return
        await self._cache.replace_source_people(
            project_id,
            [
                StoredPerson(
                    person_id=p.person_id,
                    display_name=p.display_name,
                    detail=p.detail,
                    native_id=p.native_id,
                    origin="source",
                )
                for p in listed
            ],
        )

    async def people_for_project(self, project_id: str) -> ProjectPeople:
        """The people a project offers: a synced project's source list, a local project's own."""
        row = await self._cache.get_project_row(project_id)
        if row is None:
            raise NotFoundError(f"project not found: {project_id}")
        return await self._people(str(row["source"]), project_id)

    async def people_for_item(self, item_id: str) -> ProjectPeople:
        """The people an item can be assigned to or mention, following the item's own source."""
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(f"item not found: {item_id}")
        project_id = row.get("project_id")
        return await self._people(str(row["source"]), str(project_id) if project_id else None)

    async def _people(self, source: str, project_id: str | None) -> ProjectPeople:
        stored = await self._cache.list_project_people(project_id) if project_id else []
        if is_local(source):
            local = [p for p in stored if p.origin == "local"]
            return ProjectPeople(project_id, source, local, True, None)
        people = [p for p in stored if p.origin == "source"]
        provider = self._sources.get(source)
        if not (
            people_capable(provider, source)
            and lookup.has_capability(source, Capability.SET_ASSIGNEE)
        ):
            return ProjectPeople(project_id, source, people, False, None)
        if not people and provider.people_unavailable_note:
            return ProjectPeople(
                project_id, source, people, False, provider.people_unavailable_note
            )
        return ProjectPeople(project_id, source, people, True, None)


__all__ = ["REFRESH_JOB", "PeopleCollaborator", "ProjectPeople"]
