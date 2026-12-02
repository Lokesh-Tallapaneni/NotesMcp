"""Record types and records: define a project's data shapes, write records, read them back.

Four routes are also MCP tools (``record_types``, ``find_records``, ``write_record``,
``link_record``); defining and editing types, archiving and deleting stay HTTP-only.
"""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import RecordValidationError
from notesmcp.core.records import RecordTypeDef
from notesmcp.security.scope import current_actor, require_scope
from notesmcp.services import record_pages, record_reads, records
from notesmcp.services import record_types as type_service
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.record_schemas import RecordPayload

types_router = APIRouter(prefix="/record-types", tags=["records"])
router = APIRouter(prefix="/records", tags=["records"])
search_router = APIRouter(prefix="/record-search", tags=["records"])
routers = (types_router, router, search_router)

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


def _author() -> str:
    actor = current_actor()
    return actor.label if actor is not None else "web"


def _definition(data: dict[str, Any]) -> RecordTypeDef:
    try:
        return RecordTypeDef.from_json(data)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RecordValidationError.single(
            "definition", "invalid_definition", f"a record type definition ({exc})"
        ) from exc


def _filters(raw: list[Any] | None) -> list[record_reads.RecordFilter]:
    built = []
    for index, item in enumerate(raw or []):
        if not isinstance(item, dict) or "field" not in item or "op" not in item:
            raise RecordValidationError.single(
                f"filters[{index}]", "invalid_filter", "an object with field, op and value", item
            )
        built.append(record_reads.RecordFilter(str(item["field"]), item["op"], item.get("value")))
    return built


@types_router.get(
    "",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Start here for structured records. Without type_name: the project's record types "
        "(name, purpose, record count, types they point to). With type_name: that type's "
        "fields, rules, unique key and summary fields. Read it before write_record."
    ),
)
async def record_types(agg: _Agg, project_id: str, type_name: str | None = None) -> RecordPayload:
    """Describe a project's record types, briefly or one type in full."""
    return RecordPayload.of(await type_service.describe_types(agg, project_id, type_name))


@search_router.get("")
async def search_record_text(agg: _Agg, q: str = "", limit: int = 10) -> RecordPayload:
    """Records of every project whose text fields contain the words (for the search page)."""
    return RecordPayload.of(await record_pages.search_records(agg, q, limit))


@types_router.get("/overview")
async def record_types_overview(agg: _Agg) -> RecordPayload:
    """Every project that has record types, with each type in the short form."""
    return RecordPayload.of(await record_pages.overview(agg))


@types_router.post("", dependencies=[needs_scope("write")])
async def define_record_type(
    agg: _Agg,
    project_id: Annotated[str, Body(embed=True)],
    definition: Annotated[dict[str, Any], Body(embed=True)],
) -> RecordPayload:
    """Define a record type from its JSON definition."""
    row = await type_service.define_type(agg, project_id, _definition(definition), author=_author())
    return RecordPayload.of(row)


@types_router.post("/{type_id}", dependencies=[needs_scope("write")])
async def edit_record_type(
    agg: _Agg,
    type_id: str,
    definition: Annotated[dict[str, Any], Body(embed=True)],
    confirm_breaking: Annotated[bool, Body(False, embed=True)] = False,
) -> RecordPayload:
    """Replace a type's definition; a breaking edit that affects records needs confirmation."""
    row = await type_service.edit_type(
        agg, type_id, _definition(definition), author=_author(), confirm_breaking=confirm_breaking
    )
    return RecordPayload.of(row)


@types_router.post("/{type_id}/mode", dependencies=[needs_scope("write")])
async def set_record_type_mode(
    agg: _Agg, type_id: str, mode: Annotated[str, Body(embed=True)]
) -> RecordPayload:
    """Switch a type between report and enforce; enforce is refused while records break it."""
    return RecordPayload.of(await type_service.set_mode(agg, type_id, mode, author=_author()))


@types_router.post("/{type_id}/archive", dependencies=[needs_scope("write")])
async def archive_record_type(agg: _Agg, type_id: str) -> dict[str, bool]:
    """Hide a record type and its records from default reads."""
    await type_service.archive_type(agg, type_id)
    return {"ok": True}


@router.post(
    "/find",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Read records of one type in small pages: compact rows (the type's summary fields), "
        "total and a next cursor. Optional: record_id for one full record; filters "
        "[{field, op, value}] with op eq/ne/lt/lte/gt/gte/contains; sort; fields; include "
        "(a reference field to expand, or 'referenced_by'); q (words to find in text fields); "
        "limit (default 25)."
    ),
)
async def find_records(
    agg: _Agg,
    project_id: Annotated[str, Body(embed=True)],
    type_name: Annotated[str, Body(embed=True)],
    record_id: Annotated[str | None, Body(None, embed=True)] = None,
    filters: Annotated[list[Any] | None, Body(None, embed=True)] = None,
    sort: Annotated[str | None, Body(None, embed=True)] = None,
    descending: Annotated[bool, Body(False, embed=True)] = False,
    fields: Annotated[list[str] | None, Body(None, embed=True)] = None,
    include: Annotated[list[str] | None, Body(None, embed=True)] = None,
    limit: Annotated[
        int, Body(limits.RECORD_DEFAULT_LIMIT, embed=True)
    ] = limits.RECORD_DEFAULT_LIMIT,
    cursor: Annotated[str | None, Body(None, embed=True)] = None,
    include_archived: Annotated[bool, Body(False, embed=True)] = False,
    q: Annotated[str | None, Body(None, embed=True)] = None,
) -> RecordPayload:
    """Find records of a type, as compact rows."""
    found = await record_reads.find_records(
        agg,
        project_id,
        type_name,
        record_id=record_id,
        filters=_filters(filters),
        sort=sort,
        descending=descending,
        fields=fields,
        include=include or (),
        limit=limit,
        cursor=cursor,
        include_archived=include_archived,
        q=q,
    )
    return RecordPayload.of(found)


@router.post(
    "",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Create or change one record. values is a patch: a null clears a field. Pass record_id "
        "to update by id, or upsert=true to create-or-update on the type's unique key (no "
        "duplicates). Returns {record, created, violations}; a rule break comes back as a "
        "422 listing every error with path, rule, expected, received and options."
    ),
)
async def write_record(
    agg: _Agg,
    project_id: Annotated[str, Body(embed=True)],
    type_name: Annotated[str, Body(embed=True)],
    values: Annotated[dict[str, Any], Body(embed=True)],
    record_id: Annotated[str | None, Body(None, embed=True)] = None,
    upsert: Annotated[bool, Body(False, embed=True)] = False,
) -> RecordPayload:
    """Write a record."""
    require_scope("write")  # before validation, so a read key learns nothing about the input
    result = await records.write_record(
        agg, project_id, type_name, values, record_id=record_id, upsert=upsert, author=_author()
    )
    return RecordPayload.of(
        {
            "record": record_reads.record_view(result.record),
            "created": result.created,
            "violations": list(result.violations),
        }
    )


@router.get("/{record_id}")
async def record_page(agg: _Agg, record_id: str) -> RecordPayload:
    """One record with its type, resolved references, what points at it, links and violations."""
    return RecordPayload.of(await record_pages.record_page(agg, record_id))


@router.post(
    "/{record_id}/links",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Link a record to an ordinary note or task (action 'link'), or remove that link "
        "(action 'remove'). link_type is related_to, implements, references or duplicates. "
        "To point one record at another, set the reference field with write_record instead."
    ),
)
async def link_record(
    agg: _Agg,
    record_id: str,
    item_id: Annotated[str, Body(embed=True)],
    link_type: Annotated[str, Body("related_to", embed=True)] = "related_to",
    action: Annotated[str, Body("link", embed=True)] = "link",
) -> dict[str, bool]:
    """Link or unlink a record and a note or task."""
    require_scope("write")
    if action not in ("link", "remove"):
        raise RecordValidationError.single("action", "invalid_action", "link or remove", action)
    await records.link_record(agg, record_id, item_id, link_type, remove=action == "remove")
    return {"ok": True}


@router.post("/{record_id}/archive", dependencies=[needs_scope("write")])
async def archive_record(
    agg: _Agg, record_id: str, archived: Annotated[bool, Body(True, embed=True)] = True
) -> dict[str, bool]:
    """Hide a record from default reads, or bring it back."""
    await records.archive_record(agg, record_id, archived)
    return {"ok": True}


@router.post("/{record_id}/delete", dependencies=[needs_scope("write")])
async def delete_record(agg: _Agg, record_id: str) -> dict[str, bool]:
    """Delete a record nothing points at; a referenced one is refused with its dependents named."""
    await records.delete_record(agg, record_id)
    return {"ok": True}


__all__ = ["router", "routers"]
