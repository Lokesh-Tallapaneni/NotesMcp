"""Shared record-type fixtures: a hierarchy (jobs), a many-to-many (books) and a flat type."""

from __future__ import annotations

from typing import Literal

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef

Mode = Literal["report", "enforce"]

STATUSES = ("applied", "interview", "offer", "rejected")


def job_types(mode: Mode = "enforce") -> dict[str, RecordTypeDef]:
    company = RecordTypeDef(
        name="Company",
        purpose="An employer",
        fields=(
            FieldDef("name", FieldKind.TEXT, required=True, max_length=200),
            FieldDef("website", FieldKind.TEXT),
            FieldDef("notes", FieldKind.TEXT, long=True),
        ),
        summary_fields=("name",),
        key_fields=("name",),
        mode=mode,
    )
    contact = RecordTypeDef(
        name="Contact",
        purpose="A person I messaged",
        fields=(
            FieldDef("name", FieldKind.TEXT, required=True),
            FieldDef("role", FieldKind.TEXT),
            FieldDef("company", FieldKind.REFERENCE, target_type="Company"),
        ),
        summary_fields=("name", "role"),
        key_fields=("name",),
        mode=mode,
    )
    job = RecordTypeDef(
        name="Job",
        purpose="A role I applied to",
        fields=(
            FieldDef("title", FieldKind.TEXT, required=True, max_length=200),
            FieldDef("company", FieldKind.REFERENCE, required=True, target_type="Company"),
            FieldDef("contacts", FieldKind.REFERENCE, target_type="Contact", many=True),
            FieldDef("status", FieldKind.ENUM, options=STATUSES, default="applied"),
            FieldDef(
                "salary",
                FieldKind.OBJECT,
                fields=(
                    FieldDef("min", FieldKind.NUMBER, minimum=0),
                    FieldDef("max", FieldKind.NUMBER, minimum=0),
                    FieldDef("currency", FieldKind.TEXT, max_length=3),
                ),
            ),
            FieldDef("applied_on", FieldKind.DATE),
            FieldDef(
                "tags",
                FieldKind.LIST,
                item=FieldDef("item", FieldKind.TEXT, max_length=40),
                max_items=10,
            ),
            FieldDef("description", FieldKind.TEXT, long=True),
        ),
        summary_fields=("title", "company", "status"),
        key_fields=("company", "title"),
        mode=mode,
    )
    return {"Company": company, "Contact": contact, "Job": job}


def book_types(mode: Mode = "enforce") -> dict[str, RecordTypeDef]:
    author = RecordTypeDef(
        name="Author",
        purpose="A writer",
        fields=(FieldDef("name", FieldKind.TEXT, required=True),),
        summary_fields=("name",),
        key_fields=("name",),
        mode=mode,
    )
    tag = RecordTypeDef(
        name="Tag",
        purpose="A topic",
        fields=(FieldDef("label", FieldKind.TEXT, required=True),),
        summary_fields=("label",),
        key_fields=("label",),
        mode=mode,
    )
    book = RecordTypeDef(
        name="Book",
        purpose="Something to read",
        fields=(
            FieldDef("title", FieldKind.TEXT, required=True),
            FieldDef("authors", FieldKind.REFERENCE, target_type="Author", many=True),
            FieldDef("tags", FieldKind.REFERENCE, target_type="Tag", many=True),
            FieldDef("year", FieldKind.NUMBER, minimum=0),
        ),
        summary_fields=("title", "year"),
        key_fields=("title",),
        mode=mode,
    )
    return {"Author": author, "Tag": tag, "Book": book}


def meeting_type(mode: Mode = "enforce") -> RecordTypeDef:
    return RecordTypeDef(
        name="Meeting",
        purpose="A meeting and what was decided",
        fields=(
            FieldDef("title", FieldKind.TEXT, required=True),
            FieldDef("held_on", FieldKind.DATE, required=True),
            FieldDef(
                "attendees", FieldKind.LIST, item=FieldDef("item", FieldKind.TEXT), min_items=1
            ),
            FieldDef("decision", FieldKind.TEXT),
        ),
        summary_fields=("title", "held_on"),
        mode=mode,
    )


def all_shapes() -> list[RecordTypeDef]:
    return [*job_types().values(), *book_types().values(), meeting_type()]
