"""The review queue and the activity feed."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class ChangeEntryResponse(WireModel):
    """The fields every change-log entry shows, whichever list it appears in."""

    id: int
    item_id: str
    item_title: str | None
    source: str | None
    is_task: bool | None
    op: str
    actor: str | None
    actor_kind: str
    is_agent: bool
    at: str


class ChangePreviewResponse(WireModel):
    """A new item as it looks now: title, project, due date and the start of its notes."""

    title: str
    project_name: str | None
    due_at: str | None
    is_task: bool
    excerpt: str


class ChangeResponse(ChangeEntryResponse):
    """One change-log entry."""

    request_id: str | None
    item_exists: bool
    # Field name to [old, new]; free-form because the fields differ per operation.
    diff: dict[str, Any] | None
    review: str | None  # pending, accepted, reverted or dismissed; null when not reviewed
    refused: bool
    needed: str | None  # the scope a refused write needed
    revertable: bool
    preview: ChangePreviewResponse | None


class ChangesResponse(PageFields):
    """``total`` counts the changes waiting for review (with ``review=pending``)."""

    items: list[ChangeResponse]
    # Project and parent ids a diff mentions, to the name to show.
    names: dict[str, str]


class ReviewedChangeResponse(WireModel):
    """A change after you accepted, reverted or put it back (``review_state`` is then null)."""

    id: int
    item_id: str
    review_state: str | None


class AcceptedResponse(WireModel):
    """How many pending changes ``accept-all`` accepted, and which, newest first."""

    accepted: int
    change_ids: list[int]
