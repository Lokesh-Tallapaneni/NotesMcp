"""People of a project."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class PersonResponse(WireModel):
    """One person; ``id`` is what an assignee write or an @[Name](person:id) mention takes."""

    id: str
    name: str
    detail: str | None = None


class ProjectPeopleResponse(PageFields):
    """A project's people and whether its items can be assigned (``note`` says why not).

    ``can_add``: the project keeps its own list, so a new name joins it. One bounded page:
    ``next_cursor`` is always null and ``total`` counts everyone.
    """

    items: list[PersonResponse]
    source: str
    can_assign: bool
    can_add: bool
    note: str | None = None
    total: int
