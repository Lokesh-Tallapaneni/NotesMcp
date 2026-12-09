"""The people of a project, for the assignee picker, the @ picker and MCP clients."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.models import is_local, validate_assignee

if TYPE_CHECKING:
    from notesmcp.aggregator.people import ProjectPeople
    from notesmcp.aggregator.service import AggregatorService


class PersonRow(TypedDict):
    """One person as the pickers show them; ``id`` is what an assignee write or mention takes."""

    id: str
    name: str
    detail: str | None


# One bounded page: a workspace larger than this lists its first people by name.
PEOPLE_LIMIT = 500


class PeopleView(TypedDict):
    """A project's people, whether its items can be assigned, and whether it takes new names."""

    items: list[PersonRow]
    source: str
    can_assign: bool
    can_add: bool
    note: str | None
    next_cursor: None
    limit: int
    total: int


def _view(found: ProjectPeople) -> PeopleView:
    return {
        "items": [
            {"id": p.person_id, "name": p.display_name, "detail": p.detail}
            for p in found.people[:PEOPLE_LIMIT]
        ],
        "source": found.source,
        "can_assign": found.can_assign,
        "can_add": is_local(found.source),
        "note": found.note,
        "next_cursor": None,
        "limit": PEOPLE_LIMIT,
        "total": len(found.people),
    }


async def list_project_people(agg: AggregatorService, project_id: str) -> PeopleView:
    """The project's people; a synced project with none stored yet is fetched first."""
    await agg.ensure_people_fresh(project_id)
    return _view(await agg.people_for_project(project_id))


async def _require_local_project(agg: AggregatorService, project_id: str) -> None:
    row = await agg.cache.get_project_row(project_id)
    if row is None:
        raise NotFoundError(f"project not found: {project_id}")
    if not is_local(str(row["source"])):
        raise ValidationError(
            field="project_id",
            reason="A synced project's people come from its source; add them there.",
        )


async def add_local_person(agg: AggregatorService, project_id: str, name: str) -> PersonRow:
    """Add a name to a local project's people."""
    await _require_local_project(agg, project_id)
    clean = validate_assignee(name, "name")
    if not clean:
        raise ValidationError(field="name", reason="must not be empty")
    if set(clean) & {"]", ")"}:
        raise ValidationError(field="name", reason="A name in People cannot contain ] or ).")
    added = await agg.cache.add_local_person(project_id, clean)
    return {"id": added.person_id, "name": added.display_name, "detail": None}


async def remove_local_person(agg: AggregatorService, project_id: str, person_id: str) -> None:
    """Remove a name from a local project's people; items assigned to it keep the name."""
    await _require_local_project(agg, project_id)
    await agg.cache.remove_local_person(project_id, person_id)


__all__ = [
    "PeopleView",
    "PersonRow",
    "add_local_person",
    "list_project_people",
    "remove_local_person",
]
