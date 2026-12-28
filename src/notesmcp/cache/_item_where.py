"""The WHERE clauses that pick item rows: one builder for the list, its page and its counts."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from notesmcp.cache._types import (
    SYNCED_ASSIGNEE_NAMES_SQL,
    contains_pattern,
    fold_function,
    instant,
    search_filters_sql,
    utc_iso,
    visible_items_sql,
)
from notesmcp.core.fence import Fence
from notesmcp.core.models import ItemQuery


def item_where(
    fence: Fence | None,
    *,
    source: str | None = None,
    assigned_to_me: bool | None = None,
    is_task: bool | None = None,
    done: bool | None = None,
    due_before: datetime | None = None,
    due_after: datetime | None = None,
    include_snoozed: bool = False,
    include_archived: bool = False,
    project_id: str | None = None,
    tag_ids: frozenset[str] | None = None,
    no_project: bool = False,
    snoozed_between: tuple[datetime, datetime] | None = None,
    has_due: bool | None = None,
    archived_only: bool = False,
    pinned: bool | None = None,
    created_after: datetime | None = None,
    done_after: datetime | None = None,
    updated_before: datetime | None = None,
    ready_only: bool = False,
    project_name: str | None = None,
    tags: tuple[str, ...] = (),
    blocked: bool = False,
    assignee: str | None = None,
    mention: str | None = None,
    mine_name: str | None = None,
    item_type: str | None = None,
    state: str | None = None,
    overdue_before: datetime | None = None,
    not_overdue_before: datetime | None = None,
    due_from: datetime | None = None,
    due_until: datetime | None = None,
    no_due: bool = False,
    snoozed_after: datetime | None = None,
    number: int | None = None,
    ref_matches: tuple[tuple[str, str], ...] | None = None,
    text_match: str | None = None,
) -> tuple[list[str], list[Any]]:
    """The WHERE clauses and parameters that pick ``find_item_rows``' rows."""
    params: list[Any] = []
    wheres: list[str] = ["is_placeholder = 0"]
    if source is not None:
        wheres.append("source = ?")
        params.append(source)
    if pinned is not None:
        wheres.append(f"id {'' if pinned else 'NOT '}IN (SELECT item_id FROM pinned_items)")
    hidden, hidden_params = visible_items_sql(
        include_archived=include_archived,
        include_snoozed=include_snoozed,
        archived_only=archived_only,
        fence=fence,
    )
    wheres.extend(hidden)
    params.extend(hidden_params)
    if project_id is not None:
        wheres.append("project_id = ?")
        params.append(project_id)
    if snoozed_between is not None:
        wheres.append(
            f"{instant('snoozed_until')} >= julianday(?) "
            f"AND {instant('snoozed_until')} < julianday(?)"
        )
        params.extend(utc_iso(t) for t in snoozed_between)
    if created_after is not None:
        wheres.append("created_at >= ?")
        params.append(utc_iso(created_after))
    if done_after is not None:
        wheres.append("done_at >= ?")
        params.append(utc_iso(done_after))
    if due_before is not None:
        wheres.append(f"{instant('due_at')} < julianday(?)")
        params.append(utc_iso(due_before))
    if due_after is not None:
        wheres.append(f"{instant('due_at')} >= julianday(?)")
        params.append(utc_iso(due_after))
    if has_due is not None:
        wheres.append("due_at IS NOT NULL" if has_due else "due_at IS NULL")
    if tag_ids:
        placeholders = ",".join("?" * len(tag_ids))
        wheres.append(
            f"id IN (SELECT item_id FROM item_tags WHERE tag_id IN ({placeholders}) "
            f"GROUP BY item_id HAVING COUNT(DISTINCT tag_id) = ?)"
        )
        params.extend(list(tag_ids))
        params.append(len(tag_ids))
    # Every filter search_filters_sql knows is written there once, not again here.
    named = ItemQuery(
        is_task=is_task,
        done=done,
        no_project=no_project,
        assigned_to_me=assigned_to_me,
        ready_only=ready_only,
        updated_before=updated_before,
        project_name=project_name,
        tags=tags,
        blocked=blocked,
        assignee=assignee,
        mention=mention,
        mine_name=mine_name,
        item_type=item_type,
        state=state,
        overdue_before=overdue_before,
        not_overdue_before=not_overdue_before,
        due_from=due_from,
        due_until=due_until,
        no_due=no_due,
        snoozed_after=snoozed_after,
        number=number,
        ref_matches=ref_matches,
    )
    if text_match:
        # The Tasks search: part of the title, a tag, the project name or an assignee.
        like = contains_pattern(text_match)
        # ASCII text keeps the indexed lower(); other scripts need the Unicode-aware ulower().
        fold = fold_function(text_match)
        # Tags, projects and assignees are matched once (IN lists), not per item row.
        wheres.append(
            f"({fold}(title) LIKE ? ESCAPE '!' "
            f"OR project_id IN (SELECT id FROM projects WHERE {fold}(name) LIKE ? ESCAPE '!') "
            "OR id IN (SELECT it.item_id FROM item_tags it WHERE it.tag_id IN "
            f"(SELECT id FROM tags WHERE {fold}(name) LIKE ? ESCAPE '!')) "
            "OR id IN (SELECT item_id FROM item_assignees "
            f"WHERE {fold}(assignee) LIKE ? ESCAPE '!') "
            # Apart from the outer row, so its titles are still read from the index alone.
            "OR id IN (SELECT s.id FROM items s WHERE s.source <> 'local' "
            f"AND json_valid(s.raw_payload) AND {fold}({SYNCED_ASSIGNEE_NAMES_SQL.format(p='s.')}) "
            "LIKE ? ESCAPE '!'))"
        )
        params.extend([like] * 5)
    named_clauses, named_params = search_filters_sql(named)
    wheres.extend(named_clauses)
    params.extend(named_params)
    return wheres, params


__all__ = ["item_where"]
