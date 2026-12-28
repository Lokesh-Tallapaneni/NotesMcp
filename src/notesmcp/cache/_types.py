"""Value types shared by the unified cache and its mixins."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from notesmcp.core.fence import Fence
from notesmcp.core.models import ORDER_BY_COLUMN, ORDER_DIRECTION, ItemQuery  # noqa: F401

# "No limit" for sets that must be exact (assigned-to-me): the largest LIMIT both backends take;
# SQLite's -1 is an error on Postgres and a NULL limit is an error on SQLite.
NO_LIMIT = 2**63 - 1
# Ids bound per statement; SQLite refuses more than 32,766 variables in one.
ID_CHUNK = 500


# The assignee a source gave a synced item, from the ItemMeta keys of its payload
# (providers/item_meta.py). SQLite reads it, so a summary row that leaves raw_payload out still
# carries it and nothing parses the payload in Python. Format with the table prefix
# (``p='i.'``).
SYNCED_ASSIGNEE_SQL = (
    "CASE WHEN json_valid({p}raw_payload) THEN COALESCE("
    "NULLIF(json_extract({p}raw_payload, '$.assignee.displayName'), ''), "
    "NULLIF(json_extract({p}raw_payload, '$.assignee.uniqueName'), '')) END"
)


# The id an assignee write takes for that person (login, user id, email), for the picker.
SYNCED_ASSIGNEE_ID_SQL = (
    "CASE WHEN json_valid({p}raw_payload) THEN "
    "NULLIF(json_extract({p}raw_payload, '$.assignee.uniqueName'), '') END"
)


# Both names a source gave that assignee, as one text to look for part of a name in.
SYNCED_ASSIGNEE_NAMES_SQL = (
    "COALESCE(json_extract({p}raw_payload, '$.assignee.displayName'), '') || ' ' || "
    "COALESCE(json_extract({p}raw_payload, '$.assignee.uniqueName'), '')"
)


def chunks(ids: Sequence[str], size: int = ID_CHUNK) -> Iterator[list[str]]:
    """``ids`` in consecutive lists of at most ``size``, so each fits in one statement."""
    for start in range(0, len(ids), size):
        yield list(ids[start : start + size])


def utc_iso(moment: datetime) -> str:
    """``moment`` as a UTC ISO string, the form timestamps are stored and compared in."""
    if moment.tzinfo is None:
        raise ValueError(f"naive datetime has no time zone: {moment.isoformat()}")
    return moment.astimezone(UTC).isoformat()


def instant(column: str) -> str:
    """SQL for a timestamp column as an instant.

    ``due_at`` and ``snoozed_until`` keep the offset the client sent, so comparing their text
    against a UTC boundary would be off by that offset; ``julianday`` compares the instants, and
    both backends index ``julianday(due_at)`` and ``julianday(snoozed_until)``.
    """
    return f"julianday({column})"


def contains_pattern(text: str) -> str:
    """A LIKE pattern matching ``text`` anywhere, literally; use it with ``ESCAPE '!'``."""
    escaped = text.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def fold_function(text: str) -> str:
    """The SQL lower-casing function to compare with ``text``: the indexed ASCII one when enough."""
    return "lower" if text.isascii() else "ulower"


def visible_items_sql(
    prefix: str = "",
    *,
    include_archived: bool = False,
    include_snoozed: bool = False,
    archived_only: bool = False,
    fence: Fence | None = None,
) -> tuple[list[str], list[Any]]:
    """What every item list and search hides by default: archived items, items in archived
    projects, and items snoozed until later. ``archived_only`` is the Archive page; a ``fence``
    keeps to its projects (the Inbox, having none, is outside every fence)."""
    p = prefix
    clauses, params = fence_sql(fence, f"{p}project_id")
    if archived_only:
        clauses.append(f"{p}archived = 1")
    elif not include_archived:
        clauses.append(f"{p}archived = 0")
        clauses.append(
            f"({p}project_id IS NULL OR {p}project_id NOT IN "
            "(SELECT id FROM projects WHERE archived = 1))"
        )
    if not include_snoozed:
        clauses.append(
            f"({p}snoozed_until IS NULL OR {instant(p + 'snoozed_until')} <= julianday(?))"
        )
        params.append(utc_iso(datetime.now(UTC)))
    return clauses, params


def fence_sql(fence: Fence | None, column: str) -> tuple[list[str], list[Any]]:
    """The clause keeping ``column`` (a project id) inside ``fence``; none without a fence."""
    if fence is None:
        return [], []
    if not fence.read:
        return ["1 = 0"], []
    ids = sorted(fence.read)
    return [f"{column} IN ({','.join('?' * len(ids))})"], list(ids)


def fenced_items_sql(fence: Fence | None, *columns: str) -> tuple[str, list[Any]]:
    """`` AND ...`` keeping every item id in ``columns`` inside ``fence``; empty without one."""
    if fence is None:
        return "", []
    project, params = fence_sql(fence, "project_id")
    inner = f"SELECT id FROM items WHERE {project[0]}"
    return "".join(f" AND {c} IN ({inner})" for c in columns), params * len(columns)


def fenced_records_sql(fence: Fence | None, column: str) -> tuple[str, list[Any]]:
    """`` AND ...`` keeping the record id in ``column`` inside ``fence``; empty without one."""
    if fence is None:
        return "", []
    project, params = fence_sql(fence, "project_id")
    return f" AND {column} IN (SELECT id FROM records WHERE {project[0]})", params


def in_fence(fence: Fence | None, project_id: object) -> bool:
    """Whether a row in ``project_id`` is readable under ``fence`` (always, without one)."""
    return fence is None or fence.can_read(str(project_id) if project_id is not None else None)


def search_visibility_sql(
    filters: ItemQuery | None, prefix: str = "", fence: Fence | None = None
) -> tuple[list[str], list[Any]]:
    """:func:`visible_items_sql` for a search; ``is:snoozed`` asks for snoozed items."""
    f = filters or ItemQuery()
    return visible_items_sql(
        prefix,
        include_archived=f.include_archived,
        include_snoozed=f.include_snoozed or f.snoozed_after is not None,
        archived_only=f.archived_only,
        fence=fence,
    )


def search_filters_sql(filters: ItemQuery, prefix: str = "") -> tuple[list[str], list[Any]]:
    """``AND`` clauses and parameters; ``prefix`` qualifies columns (``"items."``)."""
    p = prefix
    # Inside a subquery a bare ``id`` is the subquery table's own column, so name the outer row.
    outer_id = f"{p}id" if p else "items.id"
    clauses: list[str] = []
    params: list[Any] = []
    if filters.is_task is not None:
        clauses.append(f"{p}is_task = ?")
        params.append(int(filters.is_task))
    if filters.done is not None:
        clauses.append(f"{p}done = ?")
        params.append(int(filters.done))
    if filters.no_project:
        clauses.append(f"{p}project_id IS NULL")
    if filters.assigned_to_me is not None:
        clauses.append(f"{p}assigned_to_me = ?")
        params.append(int(filters.assigned_to_me))
    if filters.ready_only:
        clauses.append(
            "NOT EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
            f"WHERE d.blocked_id = {outer_id} AND b.done = 0 AND b.archived = 0)"
        )
    if filters.blocked:
        clauses.append(
            "EXISTS (SELECT 1 FROM dependencies d JOIN items b ON b.id = d.blocker_id "
            f"WHERE d.blocked_id = {outer_id} AND b.done = 0 AND b.archived = 0)"
        )
    if filters.updated_before is not None:
        clauses.append(f"{p}updated_at < ?")
        params.append(utc_iso(filters.updated_before))
    if filters.project_name:
        clauses.append(f"{p}project_id IN (SELECT id FROM projects WHERE name = ? COLLATE NOCASE)")
        params.append(filters.project_name)
    for tag in filters.tags:
        clauses.append(
            "EXISTS (SELECT 1 FROM item_tags it JOIN tags t ON t.id = it.tag_id "
            f"WHERE it.item_id = {outer_id} AND t.name = ? COLLATE NOCASE)"
        )
        params.append(tag)
    if filters.assignee:
        # A local item's assignee is free text beside it; a synced one's comes from the source.
        fold = fold_function(filters.assignee)
        clauses.append(
            "(EXISTS (SELECT 1 FROM item_assignees a "
            f"WHERE a.item_id = {outer_id} AND {fold}(a.assignee) LIKE ? ESCAPE '!') OR "
            f"(json_valid({p}raw_payload) AND {fold}({SYNCED_ASSIGNEE_NAMES_SQL.format(p=p)}) "
            "LIKE ? ESCAPE '!'))"
        )
        params.extend([contains_pattern(filters.assignee)] * 2)
    if filters.mention:
        # Mentions are indexed by person id; a name finds the ids that projects list it under.
        # A local item's kept comments count too; a deleted comment mentions nobody.
        named = "(SELECT person_id FROM project_people WHERE display_name = ? COLLATE NOCASE)"
        clauses.append(
            "(EXISTS (SELECT 1 FROM item_mentions m "
            f"WHERE m.item_id = {outer_id} AND (m.person_id = ? COLLATE NOCASE OR m.person_id IN "
            f"{named})) OR EXISTS (SELECT 1 FROM comment_mentions cm JOIN comments c "
            "ON c.id = cm.comment_id AND c.deleted_at IS NULL "
            f"WHERE cm.target_kind = 'item' AND cm.target_id = {outer_id} "
            f"AND (cm.person_id = ? COLLATE NOCASE OR cm.person_id IN {named})))"
        )
        params.extend([filters.mention] * 4)
    if filters.mine_name is not None:
        # "Assigned to me": what a source marks as mine, plus local items under my name.
        mine = fold_function(filters.mine_name)
        clauses.append(
            f"({p}assigned_to_me = 1 OR (? != '' AND EXISTS (SELECT 1 FROM item_assignees a "
            f"WHERE a.item_id = {outer_id} AND {mine}(trim(a.assignee)) = {mine}(trim(?)))))"
        )
        params.extend([filters.mine_name, filters.mine_name])
    if filters.item_type:
        clauses.append(
            f"(json_valid({p}raw_payload) AND "
            f"lower(json_extract({p}raw_payload, '$.work_item_type')) = ?)"
        )
        params.append(filters.item_type.lower())
    if filters.state:
        clauses.append(
            f"(json_valid({p}raw_payload) AND lower(json_extract({p}raw_payload, '$.state')) = ?)"
        )
        params.append(filters.state.lower())
    if filters.overdue_before is not None:
        clauses.append(
            f"({p}done = 0 AND {p}due_at IS NOT NULL AND {instant(p + 'due_at')} < julianday(?))"
        )
        params.append(utc_iso(filters.overdue_before))
    if filters.not_overdue_before is not None:
        clauses.append(f"({p}due_at IS NULL OR {instant(p + 'due_at')} >= julianday(?))")
        params.append(utc_iso(filters.not_overdue_before))
    if filters.due_from is not None:
        clauses.append(f"{instant(p + 'due_at')} >= julianday(?)")
        params.append(utc_iso(filters.due_from))
    if filters.due_until is not None:
        clauses.append(f"{instant(p + 'due_at')} < julianday(?)")
        params.append(utc_iso(filters.due_until))
    if filters.number is not None:
        clauses.append(f"{outer_id} IN (SELECT item_id FROM item_numbers WHERE number = ?)")
        params.append(filters.number)
    if filters.ref_matches is not None:
        matches = [f"({p}source = ? AND {p}external_id LIKE ? ESCAPE '!')"] * len(
            filters.ref_matches
        )
        clauses.append(f"({' OR '.join(matches)})" if matches else "1 = 0")
        params.extend(value for pair in filters.ref_matches for value in pair)
    if filters.no_due:
        clauses.append(f"{p}due_at IS NULL")
    if filters.snoozed_after is not None:
        clauses.append(
            f"({p}snoozed_until IS NOT NULL AND {instant(p + 'snoozed_until')} > julianday(?))"
        )
        params.append(utc_iso(filters.snoozed_after))
    return clauses, params


@dataclass(slots=True, frozen=True)
class FtsStatus:
    """Whether the full-text index covers every item row."""

    items: int
    indexed: int

    @property
    def in_sync(self) -> bool:
        return self.items == self.indexed


@dataclass(slots=True, frozen=True)
class ItemTally:
    """Per-group item counts computed in SQL."""

    total: int
    open_all: int
    open_tasks: int
    done: int


@dataclass(slots=True, frozen=True)
class ProjectTaskFigures:
    """One project's task counts over what its page lists, counted in one read."""

    total: int
    done: int
    overdue: int
    waiting: int
    # When the task overdue longest was due.
    oldest_due: str | None
    # Per week end: tasks created at or after it, and done tasks finished at or after it.
    created_after: tuple[int, ...]
    done_after: tuple[int, ...]


@dataclass(slots=True, frozen=True)
class IdempotencyRecord:
    """What an earlier create with the same idempotency key made, and the request it carried."""

    target_id: str
    request_hash: str | None
    response: str | None = None
