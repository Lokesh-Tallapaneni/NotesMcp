"""Items: the item shape, its detail and page views, history, comments and authors."""

from __future__ import annotations

from pydantic import ConfigDict, Field

from notesmcp.web.schemas._base import IsoDatetime, IsoDatetimeOpt, WireModel, omit_none
from notesmcp.web.schemas.common import PageFields
from notesmcp.web.schemas.tasks import PlanResponse


class RepeatResponse(WireModel):
    """How a task repeats; ``managed_by`` is set when the source (Todoist) owns the repeat."""

    rule: str | None
    label: str
    managed_by: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ItemResponse(WireModel):
    """One note or task."""

    id: str
    title: str
    body: str
    is_task: bool
    done: bool
    done_at: IsoDatetimeOpt
    due_at: IsoDatetimeOpt
    snoozed_until: IsoDatetimeOpt
    project_id: str | None
    tag_ids: list[str]
    created_at: IsoDatetime
    updated_at: IsoDatetime
    archived: bool
    source: str
    parent_id: str | None = None
    # This server's short number, and how a person refers to the item: "#123", or the source's
    # own number where it has one ("repo#42", "AB#1234"). Null only for an item not stored yet.
    number: int | None = None
    ref: str | None = None
    # When it was archived; left out while it is not.
    archived_at: IsoDatetimeOpt = Field(default=None, exclude_if=lambda value: value is None)
    # True when a compact listing cut the body down to a preview.
    body_truncated: bool = False
    # Tag names, sorted. Present on list and search results; null where only tag_ids are given.
    tag_names: list[str] | None = None
    # Local items: free text; synced items: the source's assignee name; null when unassigned.
    assignee: str | None = None
    # What to send back as ``assignee`` for the same person (a login, user id or email on synced
    # items, the name on local ones); null when unassigned.
    assignee_id: str | None = None
    # Pinned to the top of the Notes list; filled on item reads and writes, false elsewhere.
    pinned: bool = False
    # When it was pinned (newest pin first in the Pinned group); left out when not pinned.
    pinned_at: str | None = Field(default=None, exclude_if=lambda value: value is None)
    # Set by writes only (an empty list when nothing was skipped); left out of every list row.
    warnings: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)
    # Set by a text search only: the excerpt around the match, [term] marking it.
    snippet: str | None = Field(default=None, exclude_if=lambda value: value is None)
    # Read back as update_item takes them: priority, repeat rule key ("weeks:1"), plan day.
    priority: str | None = None
    repeat: str | None = None
    plan: str | None = None
    plan_evening: bool = False


class CommentResponse(WireModel):
    author: str
    body: str
    created_at: str
    id: str | None = None
    author_kind: str = "source"
    edited: bool = False
    editable: bool = False
    deleted: bool | None = omit_none()  # true in write_comment's answer to deleted=true


class CommentsResponse(PageFields):
    item_id: str
    source: str
    items: list[CommentResponse]
    kept: bool = False  # true when this server keeps the thread (a local item's)


class ThreadResponse(PageFields):
    items: list[CommentResponse]
    kept: bool  # false: a synced item's comments, which live at its provider


class RecordCommentsResponse(PageFields):
    record_id: str
    items: list[CommentResponse]


class RelationNodeResponse(WireModel):
    """An item referenced from a relationship (parent, child, blocker, ...)."""

    id: str
    title: str
    done: bool
    source: str
    is_placeholder: bool = False
    external_url: str | None = None
    status: str = "open"


class RelationChildResponse(RelationNodeResponse):
    """A child plus its own roll-up so the parent can show per-child progress."""

    descendants_done: int = 0
    descendants_total: int = 0


class RelationshipsResponse(WireModel):
    """Where an item sits: hierarchy, roll-up progress and dependency explanation."""

    item_id: str
    ancestors: list[RelationNodeResponse]
    children: list[RelationChildResponse]
    progress_done: int
    progress_total: int
    progress_overdue: int
    waits_on: list[RelationNodeResponse]
    holds_up: list[RelationNodeResponse]
    root_blockers: list[RelationNodeResponse]
    is_blocked: bool


class LastChangeResponse(WireModel):
    """Who last changed an item, how, and when (from the change log)."""

    actor: str
    actor_kind: str = "person"
    op: str
    at: str


class LinkedItemResponse(WireModel):
    """The other end of a link, short."""

    id: str
    title: str
    link_type: str


class ItemLinksResponse(WireModel):
    """Up to 20 links each way (``*_total`` counts all); ``unresolved`` are ``[[Title]]`` links
    that name no item yet, or several."""

    outgoing: list[LinkedItemResponse]
    outgoing_total: int
    incoming: list[LinkedItemResponse]
    incoming_total: int
    unresolved: list[str]


class SectionResponse(WireModel):
    """One heading of a note; ``chars`` counts its smaller headings too."""

    heading: str
    level: int
    chars: int


class RemoteAttachmentResponse(WireModel):
    """A file the source says is attached; `from` names that source."""

    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True)

    name: str
    # Azure gives a byte size; Notion files have none.
    size: int | None
    href: str
    source: str = Field(alias="from")


class SourceFileResponse(WireModel):
    # Its source is the item's own.
    name: str
    size: int | None
    href: str


class ItemDetailResponse(WireModel):
    """One item with its project, tags, relationships and links."""

    item: ItemResponse
    project_name: str | None
    tag_names: list[str]
    relationships: RelationshipsResponse | None = None
    last_changed: LastChangeResponse | None = None
    links: ItemLinksResponse
    # A synced item's own files; left out when it has none.
    remote_attachments: list[SourceFileResponse] | None = omit_none()
    # Only with view=outline: the headings to ask for as ``section``.
    outline: list[SectionResponse] | None = omit_none()


class ItemReadResponse(WireModel):
    """``get_item``: the fields of ``ItemDetailResponse`` for one item, or ``items`` for ids."""

    item: ItemResponse | None = omit_none()
    project_name: str | None = omit_none()
    tag_names: list[str] | None = omit_none()
    relationships: RelationshipsResponse | None = omit_none()
    last_changed: LastChangeResponse | None = omit_none()
    links: ItemLinksResponse | None = omit_none()
    remote_attachments: list[SourceFileResponse] | None = omit_none()
    outline: list[SectionResponse] | None = omit_none()
    items: list[ItemResponse] | None = omit_none()


class PassageResponse(WireModel):
    """Part of one item; ``truncated`` when it is not the whole body."""

    id: str
    ref: str | None
    title: str
    source: str
    updated_at: str
    why: str
    text: str
    truncated: bool
    headings: list[str] | None = omit_none()
    synced_at: str | None = omit_none()
    record_type: str | None = omit_none()


class LeftOutResponse(WireModel):
    id: str
    title: str
    why: str


class ContextPackResponse(WireModel):
    passages: list[PassageResponse]
    left_out: list[LeftOutResponse]
    chars: int


class ItemLinkResponse(WireModel):
    """One link on the item page; the other item's title and source are empty when it is gone."""

    item_id: str
    link_type: str
    created_at: str
    item_title: str | None
    item_source: str | None
    item_is_task: bool | None = None
    item_done: bool | None = None


class ItemViewLinksResponse(WireModel):
    outgoing: list[ItemLinkResponse]
    incoming: list[ItemLinkResponse]


class CreatedByResponse(WireModel):
    """Who created an item: the label, and whether an agent key did."""

    actor: str
    is_agent: bool


class MentionResponse(WireModel):
    """An item that mentions this one by title without linking to it."""

    id: str
    title: str
    is_task: bool
    done: bool = False


class ItemCanResponse(WireModel):
    """Which controls the item page may offer (``services.catalog.item_can``)."""

    title: bool
    body: bool
    move: bool
    snooze: bool
    archive: bool
    due: bool
    assignee: bool
    tags: bool
    repeat: bool
    comments: bool
    add_comment: bool
    done: bool
    undone: bool


class ItemViewResponse(WireModel):
    """Everything the item page shows: item, rendered body, relationships, links, history."""

    item: ItemResponse
    project_name: str | None
    tag_names: list[str]
    external_url: str
    external_id: str
    source: str
    last_changed: LastChangeResponse | None
    links: ItemViewLinksResponse
    relationships: RelationshipsResponse
    days_overdue: int
    placeholder: bool
    remote_attachments: list[RemoteAttachmentResponse]
    priority: str | None
    repeat: RepeatResponse | None
    plan: PlanResponse | None
    mentioned_in: list[MentionResponse]
    created_by: CreatedByResponse | None
    rendered_body: str
    # Each #123 the body quotes that names an item this key can see, to that item's id.
    item_refs: dict[str, str]
    # Each [[Title]] in the body that names one item (by an old title too), to that item's id.
    wikilinks: dict[str, str]
    status: str
    can: ItemCanResponse
