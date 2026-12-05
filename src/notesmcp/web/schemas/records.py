"""Records: fixed envelopes; the fields of a record itself belong to the user's record type."""

from __future__ import annotations

from typing import Any

from notesmcp.web.schemas._base import LooseModel, WireModel, omit_none


class NamedRefResponse(WireModel):
    id: str
    name: str


class RecordTypeBriefResponse(LooseModel):
    """A record type in the short form (the project overview adds its mode)."""

    name: str
    purpose: str
    records: int
    points_to: list[str]
    mode: str | None = omit_none()
    violations: int | None = omit_none()


class RecordTypesResponse(WireModel):
    types: list[RecordTypeBriefResponse]


class RecordTypeDetailResponse(LooseModel):
    """One record type with its fields, rules, unique key and summary fields."""

    id: str
    name: str
    purpose: str
    version: int
    mode: str
    key_fields: list[str]
    summary_fields: list[str]
    # Each field: name, kind, required and the rules of its kind.
    fields: list[dict[str, Any]]
    records: int
    violations: int | None = omit_none()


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


class RecordSearchResponse(WireModel):
    total: int
    truncated: bool
    rows: list[RecordSearchRowResponse]


class RecordFindResponse(LooseModel):
    """A page of records; each row is the record's id plus the fields asked for."""

    total: int
    truncated: bool
    next_cursor: str | None
    rows: list[dict[str, Any]]
    error: dict[str, Any] | None = omit_none()


class RecordPageTypeResponse(WireModel):
    name: str
    purpose: str
    version: int
    mode: str
    archived: bool
    key_fields: list[str]
    summary_fields: list[str]
    fields: list[dict[str, Any]]


class RecordRefResponse(WireModel):
    id: str
    title: str
    type: str


class RecordPageResponse(LooseModel):
    """One record with its type, resolved references, what points at it, links and violations."""

    id: str
    project: NamedRefResponse
    type: RecordPageTypeResponse
    title: str
    record: dict[str, Any]
    references: dict[str, list[RecordRefResponse]]
    referenced_by: list[dict[str, Any]]
    links: list[dict[str, Any]]
    violations: list[dict[str, Any]]


class RecordWriteResponse(LooseModel):
    record: dict[str, Any]
    created: bool
    violations: list[dict[str, Any]]


class RecordVersionResponse(WireModel):
    version: int
    summary: str
    author: str
    created_at: str


class RecordVersionsResponse(WireModel):
    versions: list[RecordVersionResponse]


class RecordViolationRowResponse(LooseModel):
    id: str
    version: int
    errors: list[dict[str, Any]]
    detected_at: str
    summary: dict[str, Any]


class RecordViolationsResponse(WireModel):
    total: int
    truncated: bool
    next_offset: int | None
    rows: list[RecordViolationRowResponse]


class RecordFailuresResponse(LooseModel):
    """Recent rejected writes with their input; the same mistake is one entry with a count."""

    total: int
    truncated: bool
    entries: list[dict[str, Any]]
