from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, TypedDict, runtime_checkable

from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.core.models import Item, ItemQuery, Project, Tag

if TYPE_CHECKING:
    from notesmcp.aggregator.provider import SyncResult


class BackendInfo(TypedDict):
    """Identity + capability snapshot for the active storage backend.

    `identity` is a small dict of human-meaningful identifiers (e.g.
    `{"repo": "owner/name"}` for GitHub, `{"path": "notesmcp.db"}` for
    SQLite). It must NOT contain credentials, tokens, or URLs with
    embedded auth — those are redacted at the adapter boundary.

    `is_remote` reflects whether the dashboard should show a "Sync now"
    button for this backend — i.e. whether the backend has a separate
    remote source of truth that needs to be pulled into the local cache.
    SQLite and Postgres return `False` even though Postgres is networked,
    because the database itself is the source of truth.
    """

    backend: str
    identity: dict[str, str]
    is_remote: bool


@runtime_checkable
class StorageAdapter(Protocol):
    """Backend contract. Adapters translate native exceptions to core errors."""

    # Lifecycle -----------------------------------------------------------
    async def open(self) -> None:
        """Acquire connections, prepare pools; safe to call once."""
        ...

    async def close(self) -> None:
        """Release everything ``open()`` acquired; idempotent."""
        ...

    async def migrate(self) -> None:
        """Apply pending schema migrations up to the current version."""
        ...

    async def sync(self) -> None:
        """Reconcile the local cache with the remote source (no-op for local backends)."""
        ...

    async def backend_info(self) -> BackendInfo:
        """Return the backend identity/capability triple. See ``BackendInfo``."""
        ...

    async def schema_versions(self) -> list[int]:
        """Return the ascending list of applied migration versions."""
        ...

    # Items ---------------------------------------------------------------
    async def get_item(self, item_id: ItemId) -> Item:
        """Return one item; raise NotFoundError if it does not exist."""
        ...

    async def create_item(self, item: Item) -> None:
        """Insert a new item; raise ConflictError if the id already exists."""
        ...

    async def update_item(self, item: Item) -> None:
        """Replace an existing item's fields; raise NotFoundError if absent."""
        ...

    async def archive_item(self, item_id: ItemId) -> None:
        """Soft-delete an item (hidden from default reads); raise NotFoundError if absent."""
        ...

    async def find_items(self, query: ItemQuery) -> list[Item]:
        """Return items matching the filters/pagination in ``query``."""
        ...

    # Projects ------------------------------------------------------------
    async def get_project(self, project_id: ProjectId) -> Project:
        """Return one project; raise NotFoundError if it does not exist."""
        ...

    async def create_project(self, project: Project) -> None:
        """Insert a new project; raise ConflictError on duplicate id."""
        ...

    async def update_project(self, project: Project) -> None:
        """Replace an existing project's fields; raise NotFoundError if absent."""
        ...

    async def archive_project(self, project_id: ProjectId) -> None:
        """Soft-delete a project; its items remain but hide from default reads."""
        ...

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        """Return every project; pass ``include_archived=True`` to include archived rows."""
        ...

    # Tags ----------------------------------------------------------------
    async def get_or_create_tag(self, name: str) -> Tag:
        """Return an existing tag by normalized name, or create it atomically."""
        ...

    async def list_tags(self) -> list[Tag]:
        """Return every tag ordered by name."""
        ...

    # Dependencies --------------------------------------------------------
    async def add_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        """Add a blocker → blocked edge; raise CycleError if it would loop."""
        ...

    async def remove_dependency(self, blocker: ItemId, blocked: ItemId) -> None:
        """Remove the blocker → blocked edge; no-op if it never existed."""
        ...

    async def list_blockers(self, item_id: ItemId) -> list[ItemId]:
        """Return items blocking ``item_id`` (direct blockers only)."""
        ...

    async def list_blocked_by_item(self, item_id: ItemId) -> list[ItemId]:
        """Return items blocked by ``item_id`` (direct dependents only)."""
        ...

    async def search(self, text: str, limit: int = 50) -> list[Item]:
        """Full-text search across item title and body."""
        ...


@runtime_checkable
class RemoteAdapter(StorageAdapter, Protocol):
    """StorageAdapter that fronts a remote backend and exposes sync diagnostics."""

    async def sync(self) -> None:
        """Reconcile local cache with the remote system (blocking)."""
        ...

    async def sync_status(self) -> dict[str, Any]:
        """Diagnostic snapshot: last sync time, cached counts, rate-limit state."""
        ...


@runtime_checkable
class SyncService(Protocol):
    """Dispatch surface for per-source sync triggers.

    Two implementers: ``AggregatorService`` (multi-source) and
    ``SingleBackendSyncAdapter`` (single ItemService-backed adapter).
    Keeps ``operations/backends.py`` and the dashboard route free of
    ``isinstance`` branching.
    """

    async def sync_source(self, name: str) -> SyncResult:
        """Trigger a sync for one named source; raise if the name is unknown."""
        ...

    async def sync_all(self) -> dict[str, SyncResult]:
        """Fan-out sync across every configured source; return per-source results."""
        ...
