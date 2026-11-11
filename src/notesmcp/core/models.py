"""Frozen domain value objects and query parameter container."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final, Literal

from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId, ProjectId, TagId

MAX_TITLE_LEN: Final[int] = 200
# Item body length ceiling — bounds a single POST /api/items or set_body call
# so an unbounded string can't be pushed into a SQLite TEXT field. 256 KiB
# is generous (fits a longer note, pasted stack trace, or a small screenshot
# data-URI); ceiling exists to close the "one POST per MAX_CONTENT_LENGTH"
# amplification path. Callers wanting to store more should attach a file.
MAX_BODY_LEN: Final[int] = 256 * 1024


def validate_body(body: str | None) -> str:
    """Coerce None → '' and enforce the MAX_BODY_LEN ceiling.

    The ceiling is measured in UTF-8 **bytes** (matching the documented
    256 KiB limit and what actually lands in the SQLite TEXT column), not
    Python characters — a body of multi-byte characters previously slipped
    up to 4x the intended size past the check.
    """
    if body is None:
        return ""
    size = len(body.encode("utf-8"))
    if size > MAX_BODY_LEN:
        raise ValidationError(
            field="body",
            reason=f"must be <= {MAX_BODY_LEN} bytes (got {size})",
        )
    return body


@dataclass(slots=True, frozen=True)
class Item:
    """A note or task in the system."""

    id: ItemId
    title: str
    body: str
    is_task: bool
    done: bool
    done_at: datetime | None
    due_at: datetime | None
    snoozed_until: datetime | None
    project_id: ProjectId | None
    tag_ids: frozenset[TagId]
    created_at: datetime
    updated_at: datetime
    archived: bool
    # Provenance: configured source name; defaults to "local" for single-backend flows.
    source: str = "local"
    parent_id: ItemId | None = None
    # Stand-in for a referenced upstream item that has not synced yet.
    is_placeholder: bool = False


@dataclass(slots=True, frozen=True)
class Project:
    """A container that groups related items."""

    id: ProjectId
    name: str
    parent_id: ProjectId | None
    archived: bool
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True, frozen=True)
class Tag:
    """A label that can be applied to items."""

    id: TagId
    name: str


def normalize_tag_name(name: str) -> str:
    """Lowercase, trim, and hyphenate a tag name; raise ValidationError if empty."""
    cleaned = name.strip().lower().replace(" ", "-")
    if not cleaned:
        raise ValidationError(field="tags", reason="tag name must not be empty")
    return cleaned


def first_line(body: str) -> str:
    """Return the first non-blank line of `body`, truncated to MAX_TITLE_LEN."""
    for line in body.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:MAX_TITLE_LEN]
    return ""


def validate_title(title: str) -> str:
    """Strip, non-empty-check, and length-cap a title; raise ValidationError on failure."""
    stripped = title.strip()
    if not stripped:
        raise ValidationError(field="title", reason="must not be empty")
    if len(stripped) > MAX_TITLE_LEN:
        raise ValidationError(field="title", reason=f"must be <= {MAX_TITLE_LEN} chars")
    return stripped


@dataclass(slots=True, frozen=True)
class Dependency:
    """Directed blocker → blocked relationship between two tasks."""

    blocker_id: ItemId
    blocked_id: ItemId


OrderBy = Literal["created", "updated", "due", "title"]
Order = Literal["asc", "desc"]

# Single source of truth for OrderBy → SQL column and Order → SQL keyword.
# Adding a new OrderBy/Order literal value here forces a mypy error at every
# call site that destructures these mappings (rather than failing at runtime
# with KeyError in 8 different adapters).
ORDER_BY_COLUMN: Mapping[OrderBy, str] = MappingProxyType(
    {
        "created": "created_at",
        "updated": "updated_at",
        "due": "due_at",
        "title": "title",
    }
)
ORDER_DIRECTION: Mapping[Order, str] = MappingProxyType({"asc": "ASC", "desc": "DESC"})


class LinkType(StrEnum):
    """Semantic kind for a cross-source ItemLink."""

    RELATED_TO = "related_to"
    IMPLEMENTS = "implements"
    REFERENCES = "references"
    DUPLICATES = "duplicates"


DEFAULT_LINK_TYPE: Final[LinkType] = LinkType.RELATED_TO

# Backwards-compatibility shim for callers that previously did
# `link_type in LINK_TYPES` against the old frozenset. StrEnum membership
# accepts string values, so this remains a drop-in replacement.
LINK_TYPES: Final[frozenset[str]] = frozenset(member.value for member in LinkType)


class SourceName(StrEnum):
    """Canonical name for a source registered in the aggregator.

    Every source (@source_provider decorated adapter) registers under one of
    these names. `local` is the SQLite/Postgres backed aggregator adapter;
    the rest are external providers. Values match what appears on the wire
    (settings, API responses, MCP tool arguments), so StrEnum-vs-string
    comparisons remain sound.
    """

    LOCAL = "local"
    GITHUB = "github"
    NOTION = "notion"
    AZURE = "azure"
    TODOIST = "todoist"
    DROPBOX = "dropbox"
    S3 = "s3"
    GDRIVE = "gdrive"


# Every registered source name in a stable, deterministic order (matches the
# order operators see on the dashboard when no NOTESMCP_SOURCES override is
# set). Consumers that want membership checks use `SourceName` directly.
ALL_SOURCE_NAMES: Final[tuple[str, ...]] = tuple(member.value for member in SourceName)

# Pseudo-source name for the local (SQLite/Postgres) backend. Used wherever
# code distinguishes the local store from remote providers (read-only guards,
# source registry). Lives in `core/` — not `aggregator/provider.py` — so
# `core` can compare against it without importing outward (F2a).
LOCAL_SOURCE: Final[str] = SourceName.LOCAL.value


def is_local(name: str) -> bool:
    """True if `name` refers to the local pseudo-source."""
    return name == LOCAL_SOURCE


@dataclass(slots=True, frozen=True)
class ItemLink:
    """Directed semantic link between two items."""

    from_item_id: ItemId
    to_item_id: ItemId
    link_type: LinkType
    created_at: datetime


@dataclass(slots=True, frozen=True)
class ItemQuery:
    """Parameters for filtering and paginating items."""

    project_id: ProjectId | None = None
    tag_ids: frozenset[TagId] = field(default_factory=frozenset)
    is_task: bool | None = None
    done: bool | None = None
    due_before: datetime | None = None
    due_after: datetime | None = None
    include_snoozed: bool = False
    include_archived: bool = False
    ready_only: bool = False
    # Only items with no project (the inbox), filtered in SQL.
    no_project: bool = False
    # Items snoozed until a moment inside [start, end), filtered in SQL.
    snoozed_between: tuple[datetime, datetime] | None = None
    done_after: datetime | None = None
    # Multi-source only: the single-backend adapters cannot filter on these.
    assigned_to_me: bool | None = None
    updated_before: datetime | None = None
    created_after: datetime | None = None
    has_due: bool | None = None
    # Keyset cursor: (sort value, id) of the last row already seen, in the query ordering.
    after: tuple[str, str] | None = None
    limit: int = 100
    offset: int = 0
    order_by: OrderBy = "updated"
    order: Order = "desc"

    def row_filters(self) -> dict[str, Any]:
        """Keyword arguments for ``UnifiedCache.find_item_rows``: the one place fields map."""
        return {
            "project_id": self.project_id,
            "tag_ids": frozenset(self.tag_ids) if self.tag_ids else None,
            "is_task": self.is_task,
            "done": self.done,
            "due_before": self.due_before,
            "due_after": self.due_after,
            "include_snoozed": self.include_snoozed,
            "include_archived": self.include_archived,
            "ready_only": self.ready_only,
            "no_project": self.no_project,
            "snoozed_between": self.snoozed_between,
            "done_after": self.done_after,
            "assigned_to_me": self.assigned_to_me,
            "updated_before": self.updated_before,
            "created_after": self.created_after,
            "has_due": self.has_due,
            "after": self.after,
            "limit": self.limit,
            "offset": self.offset,
            "order_by": self.order_by,
            "order": self.order,
        }
