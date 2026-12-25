"""Project edits and the project page read model."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ProjectId, as_project_id
from notesmcp.core.models import Project
from notesmcp.services import project_updates
from notesmcp.services._shared import (
    TASK_ROW_CAP,
    TaskRow,
    days_overdue,
    parse_time,
    project_chain,
    require_project,
    tag_names,
    task_row,
)
from notesmcp.services.item_queries import MAX_BATCH_IDS
from notesmcp.services.pagination import Page, clip_limit, paged_window, query_fingerprint


@dataclass(frozen=True, slots=True)
class ProjectWithTarget:
    """A project and its target date (ISO, or None); ``moved_to_root`` when a restore had to
    bring it back at the top level."""

    project: Project
    target_at: str | None
    moved_to_root: bool = False


async def get_project(agg: AggregatorService, project_id: str) -> ProjectWithTarget:
    project = await agg.get_project(ProjectId(project_id))
    return ProjectWithTarget(project, await project_updates.target_of(agg, project_id))


async def projects_by_ids(agg: AggregatorService, ids: list[str]) -> list[ProjectWithTarget]:
    """Projects in the order given, archived ones too; unknown ids are skipped. One query."""
    if len(ids) > MAX_BATCH_IDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_BATCH_IDS} ids per call")
    found = await agg.projects_by_ids(list(dict.fromkeys(ids)))
    targets = await project_updates.targets_by_project(agg)
    return [ProjectWithTarget(p, targets.get(str(p.id))) for p in found]


async def list_projects(
    agg: AggregatorService, *, include_archived: bool
) -> list[ProjectWithTarget]:
    projects = await agg.list_projects(include_archived=include_archived)
    targets = await project_updates.targets_by_project(agg)
    return [ProjectWithTarget(p, targets.get(str(p.id))) for p in projects]


async def update_project(
    agg: AggregatorService,
    project_id: str,
    sent: Collection[str],
    *,
    name: str | None,
    parent_id: str | None,
    target: str | None,
    expected_updated_at: datetime | None,
    archived: bool | None = None,
) -> ProjectWithTarget:
    """Apply a merge patch: only the ``sent`` fields change, and ``null`` clears one.

    Every value is checked before anything is written; name and parent change in one write.
    ``archived`` archives (true) or restores (false) the project, and is sent on its own.
    """
    if "archived" in sent:
        return await _set_archived(agg, project_id, sent, archived, expected_updated_at)
    if "name" in sent and name is None:
        raise ValidationError(field="name", reason="a project needs a name")
    if parent_id == "":
        raise ValidationError(field="parent_id", reason="null moves it to the top level")
    if "target" in sent:
        project_updates.parse_target(agg, target)
        # Before any write, so a refused target never leaves a renamed project behind.
        await require_project(agg, project_id, "write")
    moves = {"parent_id": as_project_id(parent_id)} if "parent_id" in sent else {}
    if "name" in sent or moves:
        project = await agg.update_project(
            ProjectId(project_id), name=name, expected_updated_at=expected_updated_at, **moves
        )
    elif expected_updated_at is not None:
        raise ValidationError(
            field="expected_updated_at", reason="applies when name or parent_id changes"
        )
    else:
        project = await agg.get_project(ProjectId(project_id))
    if "target" in sent:
        return ProjectWithTarget(project, await project_updates.set_target(agg, project_id, target))
    return ProjectWithTarget(project, await project_updates.target_of(agg, project_id))


async def _set_archived(
    agg: AggregatorService,
    project_id: str,
    sent: Collection[str],
    archived: bool | None,
    expected_updated_at: datetime | None,
) -> ProjectWithTarget:
    if archived is None:
        raise ValidationError(
            field="archived", reason="true archives the project, false restores it"
        )
    if set(sent) & {"name", "parent_id", "target"}:
        raise ValidationError(
            field="archived", reason="archive or restore on its own, not with other changes"
        )
    moved_to_root = False
    if archived:
        project = await agg.archive_project(
            ProjectId(project_id), expected_updated_at=expected_updated_at
        )
    else:
        project, moved_to_root = await agg.unarchive_project(
            ProjectId(project_id), expected_updated_at=expected_updated_at
        )
    target_at = await project_updates.target_of(agg, project_id)
    return ProjectWithTarget(project, target_at, moved_to_root)


class ProjectStar(TypedDict):
    id: str
    starred: bool


async def star_project(agg: AggregatorService, project_id: str, starred: bool) -> ProjectStar:
    """Star or unstar a project. A star is the person's mark, not an edit: updated_at stays."""
    # An unknown (or fenced-off) project is a 404 before a star is stored for it.
    project = await agg.get_project(ProjectId(project_id))
    await agg.cache.set_project_star(str(project.id), starred)
    return {"id": str(project.id), "starred": starred}


class ProjectView(TypedDict):
    project: dict[str, Any]
    counts: dict[str, int]
    target_at: str | None
    days_to_target: int | None
    health: str
    health_reported: bool
    updates: list[dict[str, Any]]
    burnup: list[dict[str, Any]]
    blocking: list[TaskRow]
    next_due: list[TaskRow]
    tasks: list[TaskRow]
    notes: list[dict[str, Any]]


async def project_view(agg: AggregatorService, project_id: str) -> ProjectView:
    """One project's counts, the tasks holding it up, what is due next and its notes.

    It starts from ``get_project``, as ``GET /projects/{id}`` does.
    """
    found = await get_project(agg, project_id)
    project = found.project
    now = agg.local_day.now()
    # Open tasks and notes are read apart, so neither crowds the other out of the row cap.
    rows = await agg.cache.find_item_rows(
        project_id=project_id,
        is_task=True,
        done=False,
        include_snoozed=True,
        limit=TASK_ROW_CAP,
        projection="summary",
        order_by="due",
        order="asc",
    )
    notes = await agg.cache.find_item_rows(
        project_id=project_id,
        is_task=False,
        include_snoozed=True,
        limit=TASK_ROW_CAP,
        projection="summary",
        order_by="updated",
        order="desc",
    )
    graph = await agg.relationship_graph()
    known = {str(r["id"]): r for r in await agg.cache.list_project_rows()}
    tags = await tag_names(agg, [str(r["id"]) for r in rows])
    priorities = await agg.cache.get_priorities([str(r["id"]) for r in rows])
    open_tasks = [
        task_row(r, graph=graph, projects=known, tags=tags, now=now, priorities=priorities)
        for r in rows
    ]
    dated = sorted((t for t in open_tasks if t["due_at"]), key=lambda t: str(t["due_at"]))
    counts, burnup, oldest_due = await _figures(agg, project_id, now)
    updates = await agg.cache.list_project_updates(project_id, limit=20)
    target_at = found.target_at
    target = parse_time(target_at)
    reported = (await agg.cache.get_reported_health()).get(project_id)
    health = project_updates.project_health(
        reported,
        overdue=counts["overdue"],
        waiting=counts["waiting"],
        open_tasks=counts["total"] - counts["done"],
        oldest_overdue_days=days_overdue({"due_at": oldest_due}, now),
    )
    return {
        "project": {
            "id": project_id,
            "name": project.name,
            "archived": project.archived,
            "path": _ancestors(project_id, known),
            "children": sorted(
                (
                    {"id": pid, "name": str(r["name"])}
                    for pid, r in known.items()
                    if r["parent_id"] == project_id and not r["archived"]
                ),
                key=lambda c: c["name"].lower(),
            ),
        },
        "counts": counts,
        "target_at": target_at,
        "days_to_target": (
            (target.astimezone(now.tzinfo).date() - now.date()).days if target is not None else None
        ),
        "health": health,
        "health_reported": reported is not None,
        "updates": updates,
        "burnup": burnup,
        "blocking": sorted(
            (t for t in open_tasks if t["holds_up"]), key=lambda t: -int(t["holds_up"])
        )[:5],
        "next_due": dated[:5],
        "tasks": open_tasks,
        "notes": [
            {"id": str(r["id"]), "title": r["title"], "updated_at": r["updated_at"]} for r in notes
        ],
    }


def _ancestors(project_id: str, known: dict[str, Any]) -> list[dict[str, str]]:
    """The project's parents, outermost first, as far as the caller sees them; stops at a cycle."""
    parents = project_chain(project_id, known)[1:]
    return [{"id": at, "name": str(known[at]["name"])} for at in reversed(parents)]


async def _figures(
    agg: AggregatorService, project_id: str, now: datetime, weeks: int = 4
) -> tuple[dict[str, int], list[dict[str, Any]], str | None]:
    """The task counts, the weekly burnup (scope: tasks created by then; done: finished by
    then) and the longest overdue due date, from one SQL read so they hold past the row cap and
    agree with each other.

    Same precedence as a row's status: an overdue task that also waits on a blocker is overdue.
    ``now`` is ``LocalDay.now()``, so each point's date is a local date.
    """
    start = agg.local_day.start_of(agg.local_day.today())
    ends = [now - timedelta(days=7 * back) for back in range(weeks - 1, -1, -1)]
    f = await agg.cache.get_project_task_figures(project_id, overdue_before=start, week_ends=ends)
    counts = {"done": f.done, "total": f.total, "overdue": f.overdue, "waiting": f.waiting}
    burnup = [
        {
            "at": end.date().isoformat(),
            "scope": f.total - f.created_after[i],
            "done": f.done - f.done_after[i],
        }
        for i, end in enumerate(ends)
    ]
    return counts, burnup, f.oldest_due


async def page_projects(
    agg: AggregatorService, *, include_archived: bool, limit: int, cursor: str | None
) -> Page[ProjectWithTarget]:
    """Projects with their targets, a page at a time."""
    size = clip_limit(limit)
    projects = await list_projects(agg, include_archived=include_archived)
    query = query_fingerprint("projects", include_archived)
    return paged_window(projects, cursor, size, query)
