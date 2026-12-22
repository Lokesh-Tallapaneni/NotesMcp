"""Frozen domain value objects and query parameter container."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final, Literal, get_args

from notesmcp.core import limits
from notesmcp.core.errors import ConflictError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId, TagId

MAX_TITLE_LEN: Final[int] = limits.MAX_TITLE_CHARS
# Tag names and how many one write may add: a tag is a short label, and each one is a row and a
# search-index rewrite.
MAX_TAG_LEN: Final[int] = limits.MAX_TAG_CHARS
MAX_TAGS_PER_CALL: Final[int] = limits.MAX_TAGS_PER_CALL
# Item body length ceiling — bounds a single POST /api/v1/items or set_body call
# so an unbounded string can't be pushed into a SQLite TEXT field. 256 KiB
# is generous (fits a longer note, pasted stack trace, or a small screenshot
# data-URI); ceiling exists to close the "one POST per MAX_CONTENT_LENGTH"
# amplification path. Callers wanting to store more should attach a file.
MAX_BODY_LEN: Final[int] = limits.MAX_BODY_BYTES


def require_text(value: object, field: str) -> str:
    """``value`` when it is a string, else a ``ValidationError`` naming ``field``.

    The web framework passes a JSON number or list straight through to a parameter typed ``str``,
    so the validators below check the type themselves: a wrong type is a 422, never a crash.
    """
    if not isinstance(value, str):
        raise ValidationError(field=field, reason=f"must be text, not {type(value).__name__}")
    return value


def optional_text(value: object, field: str) -> str | None:
    """``require_text`` that lets None through (an optional text field)."""
    return None if value is None else require_text(value, field)


def validate_body(body: str | None) -> str:
    """Coerce None → '' and enforce the MAX_BODY_LEN ceiling.

    The ceiling is measured in UTF-8 **bytes** (matching the documented
    256 KiB limit and what actually lands in the SQLite TEXT column), not
    Python characters — a body of multi-byte characters previously slipped
    up to 4x the intended size past the check.
    """
    if body is None:
        return ""
    size = len(require_text(body, "body").encode("utf-8"))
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
    # Provenance: the source the item came from; required, so a new adapter cannot leave it out.
    source: str
    parent_id: ItemId | None = None
    # Stand-in for a referenced upstream item that has not synced yet.
    is_placeholder: bool = False
    # Free text on local items; on synced items the source's assignee name (read-only here).
    assignee: str | None = None
    # What an assignee write takes for the same person: the name on local items, the source's
    # id (login, user id, email) on synced ones.
    assignee_id: str | None = None
    # When it was archived; None while it is not.
    archived_at: datetime | None = None
    # This server's short number (#123), and how a person refers to the item: the source's own
    # number where it has one ("repo#42", "AB#1234"), else "#123".
    number: int | None = None
    ref: str | None = None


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
    """Lowercase, trim, and hyphenate a tag name; raise ValidationError if empty or too long."""
    cleaned = require_text(name, "tags").strip().lower().replace(" ", "-")
    if not cleaned:
        raise ValidationError(field="tags", reason="tag name must not be empty")
    if len(cleaned) > MAX_TAG_LEN:
        raise ValidationError(field="tags", reason=f"tag name must be <= {MAX_TAG_LEN} chars")
    return cleaned


def normalize_tag_names(names: Iterable[str]) -> list[str]:
    """``normalize_tag_name`` for each of at most ``MAX_TAGS_PER_CALL`` names, order kept."""
    listed = list(names)
    if len(listed) > MAX_TAGS_PER_CALL:
        raise ValidationError(field="tags", reason=f"at most {MAX_TAGS_PER_CALL} tags per call")
    return [normalize_tag_name(n) for n in listed]


def first_line(body: str) -> str:
    """Return the first non-blank line of `body`, truncated to MAX_TITLE_LEN."""
    for line in body.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:MAX_TITLE_LEN]
    return ""


def validate_project_name(name: str) -> str:
    """Strip, non-empty-check, and length-cap a project name (same limit as an item title)."""
    stripped = require_text(name, "name").strip()
    if not stripped:
        raise ValidationError(field="name", reason="must not be empty")
    if len(stripped) > MAX_TITLE_LEN:
        raise ValidationError(field="name", reason=f"must be <= {MAX_TITLE_LEN} chars")
    return stripped


MAX_ASSIGNEE_LEN: Final = limits.MAX_ASSIGNEE_CHARS


def validate_assignee(value: object, field: str = "assignee") -> str | None:
    """Trim a free-text assignee or name; empty means none; at most 100 characters."""
    if value is None:
        return None
    text = require_text(value, field).strip()
    if len(text) > MAX_ASSIGNEE_LEN:
        raise ValidationError(field=field, reason=f"must be <= {MAX_ASSIGNEE_LEN} chars")
    return text or None


def require_unique_sibling_name(
    name: str,
    parent_id: str | None,
    projects: Iterable[Mapping[str, Any]],
    *,
    exclude_id: str | None = None,
) -> None:
    """Refuse a name an active sibling already has (trimmed, case-insensitive).

    ``projects`` are mappings with ``id``, ``name``, ``parent_id`` and ``archived``; archived
    projects and the project itself (``exclude_id``) never block.
    """
    wanted = name.strip().casefold()
    for p in projects:
        if p["archived"] or str(p["id"]) == exclude_id:
            continue
        if (str(p["parent_id"]) if p["parent_id"] else None) != parent_id:
            continue
        if str(p["name"]).strip().casefold() == wanted:
            raise ConflictError(f"A project named {str(p['name']).strip()} already exists here")


def validate_title(title: str) -> str:
    """Strip, non-empty-check, and length-cap a title; raise ValidationError on failure."""
    stripped = require_text(title, "title").strip()
    if not stripped:
        raise ValidationError(field="title", reason="must not be empty")
    if len(stripped) > MAX_TITLE_LEN:
        raise ValidationError(field="title", reason=f"must be <= {MAX_TITLE_LEN} chars")
    return stripped


def validate_comment_body(body: str) -> str:
    """A comment's text as written; one with nothing but spaces is refused."""
    if not require_text(body, "body").strip():
        raise ValidationError(field="body", reason="must not be empty")
    return body


# A comment this server keeps (on a local item or a record); a provider sets its own limit.
MAX_KEPT_COMMENT_CHARS = 16_000


def validate_kept_comment_body(body: str) -> str:
    """A kept comment's text: not empty and at most ``MAX_KEPT_COMMENT_CHARS`` characters."""
    body = validate_comment_body(body)
    if len(body) > MAX_KEPT_COMMENT_CHARS:
        raise ValidationError(
            field="body", reason=f"must be at most {MAX_KEPT_COMMENT_CHARS} characters"
        )
    return body


@dataclass(slots=True, frozen=True)
class Dependency:
    """Directed blocker → blocked relationship between two tasks."""

    blocker_id: ItemId
    blocked_id: ItemId


OrderBy = Literal["created", "updated", "due", "title"]
# How a text search orders its hits: by rank, by last edit (newest first) or by due date
# (soonest first, undated last). Paging keeps the order, so a sort never covers one page alone.
SearchSort = Literal["best", "updated", "due"]
SEARCH_SORTS: tuple[SearchSort, ...] = ("best", "updated", "due")
Order = Literal["asc", "desc"]
# An item's local priority, most pressing first.
PriorityLevel = Literal["urgent", "high", "medium", "low"]
PRIORITY_LEVELS: tuple[PriorityLevel, ...] = get_args(PriorityLevel)
# What find_items-style counts can be grouped by.
SummaryDimension = Literal[
    "source",
    "project",
    "status",
    "assignee",
    "tag",
    "due_week",
    "created_month",
    "created_day",
    "done_week",
    "done_day",
]
# The day dimensions a summary's ``days`` window applies to, and the column each one reads.
SUMMARY_DAY_COLUMNS: Mapping[str, str] = {"created_day": "created_at", "done_day": "done_at"}
SUMMARY_DIMENSIONS: tuple[SummaryDimension, ...] = get_args(SummaryDimension)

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


# The wire names of LinkType, for arguments that publish them as an enum.
LinkTypeName = Literal["related_to", "implements", "references", "duplicates"]
# What the link routes take: a LinkType, or "blocks", which is a dependency (from must be done
# before to) and is kept with the dependencies, not with the links.
BLOCKS: Final[str] = "blocks"
EdgeTypeName = Literal["related_to", "implements", "references", "duplicates", "blocks"]


class LinkType(StrEnum):
    """Semantic kind for a cross-source ItemLink."""

    RELATED_TO = "related_to"
    IMPLEMENTS = "implements"
    REFERENCES = "references"
    DUPLICATES = "duplicates"


DEFAULT_LINK_TYPE: Final[LinkType] = LinkType.RELATED_TO


# Pseudo-source name for the local (SQLite/Postgres) backend. Used wherever
# code distinguishes the local store from remote providers (read-only guards,
# source registry). Lives in `core/` — not `providers/contract.py` — so
# `core` can compare against it without importing outward (F2a).
LOCAL_SOURCE: Final[str] = "local"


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


_PAGING_FIELDS = frozenset({"after", "limit", "offset", "order_by", "order"})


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
    # Only archived items (the Archive page), filtered in SQL.
    archived_only: bool = False
    # True: only pinned items; False: only unpinned ones (the unified cache evaluates it).
    pinned: bool | None = None
    # Search-language filters (named, not id-based); only the unified cache evaluates them.
    project_name: str | None = None
    tags: tuple[str, ...] = ()
    blocked: bool = False
    assignee: str | None = None
    # Items whose body mentions this person (an id, or a listed name).
    mention: str | None = None
    # "Assigned to me": synced items the source marks as mine, or local items with this assignee
    # (compared trimmed and case-insensitively). "" matches only the synced ones.
    mine_name: str | None = None
    item_type: str | None = None
    state: str | None = None
    overdue_before: datetime | None = None
    # Not overdue at this instant: no due date, or due at or after it.
    not_overdue_before: datetime | None = None
    due_from: datetime | None = None
    due_until: datetime | None = None
    no_due: bool = False
    snoozed_after: datetime | None = None
    # The item numbered this (#123).
    number: int | None = None
    # Items a source's own reference names ("repo#42"): (source, external id LIKE pattern) pairs;
    # an empty tuple matches nothing, so an unknown reference finds no item.
    ref_matches: tuple[tuple[str, str], ...] | None = None
    # Keyset cursor: (sort value, id) of the last row already seen, in the query ordering.
    after: tuple[str, str] | None = None
    limit: int = 100
    offset: int = 0
    order_by: OrderBy = "updated"
    order: Order = "desc"

    def merge(self, other: "ItemQuery | None") -> "ItemQuery":
        """Combine filters (``other`` wins where both are set); paging stays from ``self``."""
        if other is None:
            return self
        merged: dict[str, Any] = {}
        for spec in fields(self):
            if spec.name in _PAGING_FIELDS:
                continue
            mine, theirs = getattr(self, spec.name), getattr(other, spec.name)
            if spec.name == "tags":
                merged[spec.name] = tuple(dict.fromkeys((*mine, *theirs)))
            elif spec.name == "tag_ids":
                merged[spec.name] = mine | theirs
            elif spec.default is False:
                merged[spec.name] = mine or theirs  # a plain flag: either side turns it on
            else:
                merged[spec.name] = theirs if theirs is not None else mine
        return replace(self, **merged)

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
            "archived_only": self.archived_only,
            "pinned": self.pinned,
            "project_name": self.project_name,
            "tags": self.tags,
            "blocked": self.blocked,
            "assignee": self.assignee,
            "mention": self.mention,
            "mine_name": self.mine_name,
            "item_type": self.item_type,
            "state": self.state,
            "overdue_before": self.overdue_before,
            "not_overdue_before": self.not_overdue_before,
            "due_from": self.due_from,
            "due_until": self.due_until,
            "no_due": self.no_due,
            "snoozed_after": self.snoozed_after,
            "number": self.number,
            "ref_matches": self.ref_matches,
            "after": self.after,
            "limit": self.limit,
            "offset": self.offset,
            "order_by": self.order_by,
            "order": self.order,
        }
