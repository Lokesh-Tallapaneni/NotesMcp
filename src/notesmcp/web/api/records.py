"""Record types and records: define a project's data shapes, write records, read them back.

Four routes are also MCP tools (``record_types``, ``find_records``, ``write_record``,
``link_record``); changing types and records goes through two HTTP-only manage routes.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from veloce import APIRouter, Body, Depends, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import RecordValidationError, ValidationError
from notesmcp.core.paths import record_url
from notesmcp.core.records import RecordTypeDef
from notesmcp.security.scope import current_actor, require_scope
from notesmcp.services import record_pages, record_reads, records
from notesmcp.services import record_types as type_service
from notesmcp.services.item_updates import parse_expected
from notesmcp.web.api._responses import (
    answer_created,
    expected_version,
    send_etag,
    version_checked,
)
from notesmcp.web.deps import get_aggregator, needs_scope
from notesmcp.web.schemas import (
    OkResponse,
    RecordErrorResponse,
    RecordFindResponse,
    RecordOverviewResponse,
    RecordPageResponse,
    RecordSearchResponse,
    RecordTypeDetailResponse,
    RecordTypeRowResponse,
    RecordTypesResponse,
    RecordWriteResponse,
)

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
async def record_types(
    agg: _Agg, project_id: str, type_name: str | None = None
) -> RecordTypesResponse | RecordTypeDetailResponse:
    """Describe a project's record types, briefly or one type in full."""
    described = await type_service.describe_types(agg, project_id, type_name)
    if "types" in described:
        return RecordTypesResponse(**described)
    return RecordTypeDetailResponse(**described)


@search_router.get("")
async def search_record_text(
    agg: _Agg, q: str = "", limit: int = 10, cursor: str | None = None
) -> RecordSearchResponse:
    """Records of every project whose text fields contain the words (for the search page)."""
    return RecordSearchResponse(**await record_pages.search_records(agg, q, limit, cursor))


@types_router.get("/overview")
async def record_types_overview(agg: _Agg) -> RecordOverviewResponse:
    """Every project that has record types, with each type in the short form."""
    return RecordOverviewResponse(**await record_pages.overview(agg))


def _needed(value: Any, field: str, action: str) -> Any:
    if value is None:
        raise ValidationError(field=field, reason=f"required for action={action}")
    return value


@types_router.post("/manage", dependencies=[needs_scope("write")])
async def manage_record_type(
    agg: _Agg,
    action: Annotated[Literal["define", "edit", "mode", "archive"], Body(embed=True)],
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    type_id: Annotated[str | None, Body(None, embed=True)] = None,
    definition: Annotated[dict[str, Any] | None, Body(None, embed=True)] = None,
    confirm_breaking: Annotated[bool, Body(False, embed=True)] = False,
    mode: Annotated[str | None, Body(None, embed=True)] = None,
) -> RecordTypeRowResponse | OkResponse:
    """Define a record type, replace its definition, switch report/enforce, or archive it.

    define needs project_id and definition; edit needs type_id and definition (a breaking edit
    that affects records needs confirm_breaking); mode needs type_id and mode; archive needs
    type_id.
    """
    if action == "define":
        project = _needed(project_id, "project_id", action)
        parsed = _definition(_needed(definition, "definition", action))
        return RecordTypeRowResponse(
            **await type_service.define_type(agg, project, parsed, author=_author())
        )
    type_ref = _needed(type_id, "type_id", action)
    if action == "edit":
        parsed = _definition(_needed(definition, "definition", action))
        row = await type_service.edit_type(
            agg, type_ref, parsed, author=_author(), confirm_breaking=confirm_breaking
        )
        return RecordTypeRowResponse(**row)
    if action == "mode":
        chosen = _needed(mode, "mode", action)
        return RecordTypeRowResponse(
            **await type_service.set_mode(agg, type_ref, chosen, author=_author())
        )
    await type_service.archive_type(agg, type_ref)
    return OkResponse()


@router.post(
    "/find",
    expose_as_mcp_tool=True,
    mcp_annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    mcp_description=(
        "Read records of one type in small pages: compact rows (the type's summary fields), "
        "total, truncated and next_cursor (pass it back as cursor). Optional: record_id for one "
        "full record; filters "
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
) -> RecordFindResponse:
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
    return RecordFindResponse(**found)


@router.post(
    "",
    expose_as_mcp_tool=True,
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Create or change one record. values is a patch: a null clears a field. Pass record_id "
        "to update by id, or upsert=true to create-or-update on the type's unique key (no "
        "duplicates). Returns {record, created, violations}; a rule break comes back as a "
        "422 listing every error with path, rule, expected, received and options. "
        "expected_updated_at (the record's updated_at you read) makes a change made since a 409."
    ),
)
async def write_record(
    request: Request,
    agg: _Agg,
    project_id: Annotated[str, Body(embed=True)],
    type_name: Annotated[str, Body(embed=True)],
    values: Annotated[dict[str, Any], Body(embed=True)],
    record_id: Annotated[str | None, Body(None, embed=True)] = None,
    upsert: Annotated[bool, Body(False, embed=True)] = False,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> RecordWriteResponse:
    """Write a record."""
    require_scope("write")  # before validation, so a read key learns nothing about the input
    expected_text, from_header = expected_version(request, expected_updated_at)
    async with version_checked(from_header):
        result = await records.write_record(
            agg,
            project_id,
            type_name,
            values,
            record_id=record_id,
            upsert=upsert,
            author=_author(),
            expected_updated_at=parse_expected(expected_text),
        )
    if result.created:
        answer_created(record_url(str(result.record["id"])))
    send_etag(str(result.record["updated_at"]))
    return RecordWriteResponse(
        record=record_reads.record_view(result.record),
        created=result.created,
        violations=[RecordErrorResponse.model_validate(v) for v in result.violations],
    )


@router.get("/{record_id}")
async def record_page(agg: _Agg, record_id: str) -> RecordPageResponse:
    """One record with its type, resolved references, what points at it, links and violations."""
    page = await record_pages.record_page(agg, record_id)
    send_etag(str(page["record"]["updated_at"]))
    return RecordPageResponse(**page)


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
) -> OkResponse:
    """Link or unlink a record and a note or task."""
    require_scope("write")
    if action not in ("link", "remove"):
        raise RecordValidationError.single("action", "invalid_action", "link or remove", action)
    await records.link_record(agg, record_id, item_id, link_type, remove=action == "remove")
    return OkResponse()


@router.post("/manage", dependencies=[needs_scope("write")])
async def manage_record(
    agg: _Agg,
    action: Annotated[Literal["archive", "restore", "delete"], Body(embed=True)],
    record_id: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Archive a record (hidden from default reads), restore it, or delete it.

    A record that others point at is refused on delete, with its dependents named.
    """
    if action == "delete":
        await records.delete_record(agg, record_id)
    else:
        await records.archive_record(agg, record_id, action == "archive")
    return OkResponse()


__all__ = ["router", "routers"]
