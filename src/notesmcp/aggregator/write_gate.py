"""The one gate every item mutation passes: agent rules, lock, fresh row, change-log capture."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from notesmcp.aggregator._change_log import _logged_write
from notesmcp.aggregator._row import iso_to_dt
from notesmcp.aggregator.agent_rules import guard
from notesmcp.aggregator.caller_cache import CallerCache
from notesmcp.core.errors import NotFoundError, StaleWriteError, ValidationError
from notesmcp.core.models import LOCAL_SOURCE, is_local
from notesmcp.security.scope import current_actor, require_project

if TYPE_CHECKING:
    from notesmcp.aggregator.locks import LockRegistry

T = TypeVar("T")


def check_expected(
    row: dict[str, Any] | None, expected: datetime | None, kind: str = "item"
) -> None:
    """Optimistic concurrency: refuse to overwrite a row changed since the caller read it."""
    if expected is None or row is None:
        return
    current = iso_to_dt(row.get("updated_at"))
    if current != expected:
        raise StaleWriteError(
            resource_id=str(row["id"]),
            current_updated_at=current.isoformat() if current else None,
            kind=kind,
        )


def project_for_write(project_id: str | None, *, field: str = "project_id") -> str | None:
    """Where a new or moved item goes; a fenced key's only project when none is named."""
    actor = current_actor()
    if actor is not None and actor.fence is not None and project_id is None:
        project_id = actor.fence.single_write_root
        if project_id is None:
            raise ValidationError(field=field, reason="required for this key")
    require_project(project_id, "write", missing=f"project not found: {project_id}")
    return project_id


def parent_for_write(parent_id: str | None, project_id: str | None = None) -> str | None:
    """A parent a project may sit under; a fenced key keeps every project inside its fence."""
    actor = current_actor()
    fence = actor.fence if actor is not None else None
    if fence is not None and parent_id is None:
        if project_id is not None and project_id in dict(fence.roots):
            return None  # a root stays in the fence wherever it sits
        raise ValidationError(field="parent_id", reason="required for this key")
    require_project(parent_id, "write", missing=f"project not found: {parent_id}")
    return parent_id


class WriteGate(CallerCache):
    """Mixed into ``WritesCollaborator``; scope and the change-log row come from its hooks."""

    _locks: LockRegistry

    def _lock(self, source: str) -> asyncio.Lock:
        """Per-source write lock (created on demand for sources not configured at startup)."""
        return self._locks[source]

    @asynccontextmanager
    async def _writing(self, row: dict[str, Any]) -> AsyncIterator[None]:
        """Hold the write lock of ``row``'s source while one item is written.

        A sync of that source does not take this lock; the item is held from the run going on
        (before and after the write, as a run may start while the write waits) so a page it read
        before the write cannot overwrite it. A provider write and its record run as one write in
        flight, so a database handoff waits for both instead of leaving the provider changed.
        """
        source = str(row["source"])
        held = None if is_local(source) else self._cache.get_source_store(source)
        external_id = row.get("external_id")
        async with self._lock(source):
            if held is None:
                yield
                return
            async with self._cache.write_in_flight():
                held.hold(str(row["id"]), external_id)
                try:
                    yield
                finally:
                    held.hold(str(row["id"]), external_id)

    @staticmethod
    def _check_expected(row: dict[str, Any], expected: datetime | None) -> None:
        check_expected(row, expected)

    async def _require_item(
        self, item_id: str, access: Literal["read", "write"] = "write"
    ) -> dict[str, Any]:
        missing = f"item not found: {item_id}"
        row = await self._cache.get_item_row(item_id)
        if row is None:
            raise NotFoundError(missing)
        require_project(row.get("project_id"), access, missing=missing)
        return row

    async def _gated(
        self,
        item_id: str,
        op: str,
        apply: Callable[[dict[str, Any]], Awaitable[T]],
        *,
        local_only: bool,
        expected_updated_at: datetime | None = None,
    ) -> T:
        """Run ``apply`` on the latest row of ``item_id`` once the rules and the lock allow it.

        ``local_only`` writes touch only this server's tables: the synced-item hold rule does not
        apply, they take the local lock and ``apply`` runs in one transaction. Other writes take
        the item source's lock and run outside a transaction so no remote call holds the writer.
        """
        first = await self._require_item(item_id)
        source = str(first["source"])
        await guard(
            self._cache,
            op,
            item_id=item_id,
            synced=not local_only and not is_local(source),
            is_note=not first["is_task"],
        )
        lock = self._lock(LOCAL_SOURCE) if local_only else self._writing(first)
        async with lock:
            # Re-read inside the lock: the row we act on must be the latest committed one.
            row = await self._require_item(item_id)
            self._check_expected(row, expected_updated_at)
            async with _logged_write(self, item_id):
                if not local_only:
                    return await apply(row)
                async with self._cache.transaction():
                    return await apply(row)


__all__ = ["WriteGate", "parent_for_write", "project_for_write"]
