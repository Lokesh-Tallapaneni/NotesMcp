"""Records: fixed envelopes; the fields of a record itself belong to the user's record type."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import LooseModel, WireModel, omit_none
from notesmcp.web.schemas.common import PageFields


class NamedRefResponse(WireModel):
    id: str
    name: str


class RecordTypeBriefResponse(WireModel):
    """A record type in the short form (the project overview adds its mode)."""

    name: str
    purpose: str
    records: int
    points_to: list[str]
    mode: str | None = omit_none()
    violations: int | None = omit_none()


class RecordTypeDetailResponse(WireModel):
    """One record type with its fields, rules, unique key and summary fields."""

    id: str
    name: str
    purpose: str
    version: int
    mode: str
    key_fields: list[str]
    # As declared; shown_fields is what compact rows carry (with none declared, REC-05a's rule).
    summary_fields: list[str]
    shown_fields: list[str]
    # Each field: name, kind, required and the rules of its kind.
    fields: list[dict[str, Any]]
    # The operators a table offers per field, and the fields it can sort by.
    filterable: dict[str, list[str]]
    sortable: list[str]
    records: int
    violations: int | None = omit_none()


class RecordTypesResponse(PageFields):
    items: list[RecordTypeBriefResponse]
    # Only when one type was asked for by name.
    type: RecordTypeDetailResponse | None = omit_none()


class RecordTypeRowResponse(LooseModel):
    """A stored record type (what define, edit and mode answer).

    It also carries ``schema``, the type's definition (a free-form object; a field of that name
    would shadow a pydantic attribute, so it is not declared).
    """

    id: str
    project_id: str
    name: str
    purpose: str
    summary_fields: list[str]
    key_fields: list[str]
    mode: str
    version: int
    archived: bool
    created_by: str
    created_at: str
    updated_at: str


class RecordOverviewProjectResponse(WireModel):
    id: str
    name: str
    types: list[RecordTypeBriefResponse]


class RecordOverviewResponse(WireModel):
    projects: list[RecordOverviewProjectResponse]


class RecordSearchRowResponse(WireModel):
    id: str
    title: str
    type: str
    project: NamedRefResponse


class RecordSearchResponse(PageFields):
    items: list[RecordSearchRowResponse]


class RecordErrorResponse(WireModel):
    """One rule a record or input breaks, in the shape every record surface returns."""

    path: str
    rule: str
    # Free-form: a sentence, a number or a list, whatever the rule names.
    expected: Any
    received: Any
    options: list[Any]


class RecordFindResponse(PageFields):
    """A page of records; each row is the record's id plus the fields asked for."""

    # The user's own fields, so each row stays open.
    items: list[dict[str, Any]]
    # With include=["violations"]: what each broken row breaks, by record id.
    violations: dict[str, list[dict[str, Any]]] | None = omit_none()


class RecordBoardColumnResponse(WireModel):
    # An option, "" for "No value", null for "Other values".
    key: str | None
    total: int
    next_cursor: str | None
    items: list[dict[str, Any]]


class RecordBoardResponse(WireModel):
    """Every column of a board grouped by one enum field: its first page and total."""

    field: str
    columns: list[RecordBoardColumnResponse]


class RecordPageTypeResponse(WireModel):
    name: str
    purpose: str
    version: int
    mode: str
    archived: bool
    key_fields: list[str]
    summary_fields: list[str]
    shown_fields: list[str]
    fields: list[dict[str, Any]]


class RecordRefResponse(WireModel):
    id: str
    title: str
    type: str
    archived: bool


class RecordReferrerResponse(WireModel):
    id: str
    title: str


class RecordReferrerGroupResponse(WireModel):
    """Records of one type pointing here through one field: the count and the first few."""

    type: str
    field: str
    count: int
    items: list[RecordReferrerResponse]


class RecordItemLinkResponse(WireModel):
    """A note or task linked to the record."""

    item_id: str
    title: str
    link_type: str


class RecordPageResponse(WireModel):
    """One record with its type, resolved references, what points at it, links and violations."""

    id: str
    project: NamedRefResponse
    type: RecordPageTypeResponse
    title: str
    # The user's own fields plus id, archived, created_at and updated_at.
    record: dict[str, Any]
    references: dict[str, list[RecordRefResponse]]
    referenced_by: list[RecordReferrerGroupResponse]
    links: list[RecordItemLinkResponse]
    violations: list[RecordErrorResponse]


class RecordChangeResponse(WireModel):
    """One entry of a record's History."""

    id: int
    # create, update, archive or restore.
    op: str
    # The key's label; actor_kind is "person", "agent" or "system".
    actor: str
    actor_kind: str
    # {field: [old, new]} for create and update; None for archive and restore.
    diff: dict[str, list[Any]] | None
    at: str


class RecordHistoryResponse(PageFields):
    """A record's History, newest first."""

    record_id: str
    items: list[RecordChangeResponse]


class RecordResponse(LooseModel):
    """One record: the user's own fields plus id, archived, created_at and updated_at."""

    id: str
    archived: bool
    created_at: str
    updated_at: str


class RecordWriteResponse(WireModel):
    # The user's own fields plus id, archived, created_at and updated_at.
    record: dict[str, Any]
    created: bool
    violations: list[RecordErrorResponse]


class RecordVersionResponse(WireModel):
    version: int
    summary: str
    author: str
    created_at: str


class RecordVersionsResponse(PageFields):
    items: list[RecordVersionResponse]


class RecordViolationRowResponse(WireModel):
    id: str
    version: int
    errors: list[RecordErrorResponse]
    detected_at: str
    # The record's compact row: its id and the type's summary fields.
    summary: dict[str, Any]


class RecordViolationsResponse(PageFields):
    items: list[RecordViolationRowResponse]


class RecordFailurePayloadResponse(WireModel):
    """The rejected input; `values` is null and `size` set when it was too big to keep."""

    # The user's own fields as sent.
    values: dict[str, Any] | None
    record_id: str | None
    upsert: bool
    clipped: bool
    size: int | None = omit_none()


class RecordFailureResponse(WireModel):
    """One logged rejected write; `count` is how often the same caller made the same mistake."""

    id: str
    project_id: str
    type_name: str
    author: str
    actor_kind: str
    errors: list[RecordErrorResponse]
    payload: RecordFailurePayloadResponse
    count: int
    first_at: str
    last_at: str


class RecordFailuresResponse(PageFields):
    """Recent rejected writes with their input; the same mistake is one entry with a count."""

    items: list[RecordFailureResponse]
