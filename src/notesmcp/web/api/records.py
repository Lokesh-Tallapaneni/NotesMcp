"""Record types and records: define a project's data shapes, write records, read them back.

Some routes are also MCP tools (reading types, finding and writing records, linking a record
to an item, one action on many records); defining types and archiving or deleting a single
record are HTTP-only.
"""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Request

from notesmcp.core import limits
from notesmcp.core.errors import RecordValidationError
from notesmcp.core.paths import record_url
from notesmcp.core.records import RecordTypeDef
from notesmcp.services import (
    record_board,
    record_bulk,
    record_changes,
    record_pages,
    record_reads,
    records,
)
from notesmcp.services import record_types as type_service
from notesmcp.services.item_updates import parse_expected
from notesmcp.web.api._responses import (
    answer_created,
    create_once,
    current_author,
    expected_version,
    request_idempotency_key,
    send_etag,
    version_checked,
)
from notesmcp.web.deps import Agg, Flag, needs_scope, read_flag
from notesmcp.web.schemas import (
    BulkResultResponse,
    RecordBoardResponse,
    RecordErrorResponse,
    RecordFindResponse,
    RecordHistoryResponse,
    RecordOverviewResponse,
    RecordPageResponse,
    RecordResponse,
    RecordSearchResponse,
    RecordTypeDetailResponse,
    RecordTypeRowResponse,
    RecordTypesResponse,
    RecordWriteResponse,
)
from notesmcp.web.serialization import serialize_bulk_result

types_router = APIRouter(prefix="/record-types", tags=["records"])
ui_types_router = APIRouter(prefix="/record-types", tags=["records"])
router = APIRouter(prefix="/records", tags=["records"])
search_router = APIRouter(prefix="/record-search", tags=["records"])
ui_router = APIRouter(prefix="/records", tags=["records"])
project_types_router = APIRouter(prefix="/projects", tags=["records"])
routers = (types_router, router, project_types_router)
ui_routers = (ui_types_router, search_router, ui_router)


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
    summary="List record types",
    mcp_description=(
        "Start here for structured records: the project's record types (name, purpose, record "
        "count, types they point to). Read one with get_record_type before write_record."
    ),
)
async def list_record_types(agg: Agg, project_id: str) -> RecordTypesResponse:
    """A project's record types in the short form."""
    types = (await type_service.describe_types(agg, project_id))["types"]
    return RecordTypesResponse.model_validate(
        {"items": types, "next_cursor": None, "limit": len(types), "total": len(types)}
    )


@project_types_router.get(
    "/{project_id}/record-types/{type_name}",
    expose_as_mcp_tool=True,
    summary="Get a record type",
    mcp_description=(
        "One record type in full: its fields, rules, unique key and summary fields. Read it "
        "before write_record."
    ),
)
async def get_record_type(agg: Agg, project_id: str, type_name: str) -> RecordTypeDetailResponse:
    """One record type's full definition, by name."""
    described = await type_service.describe_type(agg, project_id, type_name)
    return RecordTypeDetailResponse.model_validate(described)


@ui_router.post("/board", dependencies=[needs_scope("read")])
async def record_board_view(
    agg: Agg,
    project_id: Annotated[str, Body(embed=True)],
    type_name: Annotated[str, Body(embed=True)],
    field: Annotated[str, Body(embed=True)],
    filters: Annotated[list[Any] | None, Body(None, embed=True)] = None,
    q: Annotated[str | None, Body(None, embed=True)] = None,
    order_by: Annotated[str | None, Body(None, embed=True)] = None,
    order: Annotated[str, Body("asc", embed=True)] = "asc",
    fields: Annotated[list[str] | None, Body(None, embed=True)] = None,
    include_archived: Annotated[Flag, Body(False, embed=True)] = False,
    per_column: Annotated[
        int, Body(limits.RECORD_DEFAULT_LIMIT, embed=True)
    ] = limits.RECORD_DEFAULT_LIMIT,
) -> RecordBoardResponse:
    """A board of one type grouped by an enum field: every column's first page in one read."""
    board = await record_board.record_board(
        agg,
        project_id,
        type_name,
        field=field,
        filters=_filters(filters),
        q=q,
        order_by=order_by,
        order=order,
        fields=fields,
        include_archived=read_flag(include_archived, "include_archived", False),
        per_column=per_column,
    )
    return RecordBoardResponse.model_validate(board)


@search_router.get("")
async def search_record_text(
    agg: Agg, q: str = "", limit: int = 10, cursor: str | None = None
) -> RecordSearchResponse:
    """Records of every project whose text fields contain the words (for the search page)."""
    return RecordSearchResponse.model_validate(
        await record_pages.search_records(agg, q, limit, cursor)
    )


@ui_types_router.get("/overview")
async def record_types_overview(agg: Agg) -> RecordOverviewResponse:
    """Every project that has record types, with each type in the short form."""
    return RecordOverviewResponse.model_validate(await record_pages.overview(agg))


@types_router.post("", dependencies=[needs_scope("write")])
async def create_record_type(
    agg: Agg,
    project_id: Annotated[str, Body(embed=True)],
    definition: Annotated[dict[str, Any], Body(embed=True)],
) -> RecordTypeRowResponse:
    """Define a record type in a project; 201 with the stored type."""
    type_def = _definition(definition)
    row = await type_service.define_type(agg, project_id, type_def, author=current_author())
    answer_created()
    return RecordTypeRowResponse(**row)


@types_router.put("/{type_id}", dependencies=[needs_scope("write")])
async def replace_record_type(
    agg: Agg,
    type_id: str,
    definition: Annotated[dict[str, Any], Body(embed=True)],
    confirm_breaking: Annotated[Flag, Body(False, embed=True)] = False,
) -> RecordTypeRowResponse:
    """Replace a type's definition; a breaking edit that affects records needs confirm_breaking."""
    row = await type_service.edit_type(
        agg,
        type_id,
        _definition(definition),
        author=current_author(),
        confirm_breaking=read_flag(confirm_breaking, "confirm_breaking", False),
    )
    return RecordTypeRowResponse(**row)


@types_router.patch("/{type_id}", dependencies=[needs_scope("write")])
async def update_record_type(
    agg: Agg, type_id: str, mode: Annotated[str, Body(embed=True)]
) -> RecordTypeRowResponse:
    """Switch a type between report and enforce."""
    return RecordTypeRowResponse(
        **await type_service.set_mode(agg, type_id, mode, author=current_author())
    )


@types_router.post("/{type_id}/archive", dependencies=[needs_scope("write")])
async def archive_record_type(agg: Agg, type_id: str) -> RecordTypeRowResponse:
    """Hide a type and its records from default reads; 409 while another type points at it."""
    return RecordTypeRowResponse.model_validate(await type_service.archive_type(agg, type_id))


@types_router.post("/{type_id}/restore", dependencies=[needs_scope("write")])
async def restore_record_type(agg: Agg, type_id: str) -> RecordTypeRowResponse:
    """Bring an archived type and its records back; 409 while an active type has its name."""
    return RecordTypeRowResponse.model_validate(await type_service.restore_type(agg, type_id))


@router.post(
    "/find",
    dependencies=[needs_scope("read")],
    expose_as_mcp_tool=True,
    summary="Find records",
    mcp_annotations={"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    mcp_description=(
        "Read records of one type in small pages: compact rows (the type's summary fields), "
        "total and next_cursor (pass it back as cursor). Optional: record_id for one "
        "full record; filters "
        "[{field, op, value}] with op eq/ne/lt/lte/gt/gte/contains/is_empty (ne and is_empty "
        "match an empty field); order_by (a sortable field) and order (asc|desc); fields "
        "(with updated_at: row versions); include "
        "(a reference field to expand, 'referenced_by', or 'violations': what each row breaks); "
        "q (words in text fields; `a OR b`, `NOT c`); "
        "limit (default 25); fit (true: the rows that fit the size cap instead of an error)."
    ),
)
async def find_records(
    agg: Agg,
    project_id: Annotated[str, Body(embed=True)],
    type_name: Annotated[str, Body(embed=True)],
    record_id: Annotated[str | None, Body(None, embed=True)] = None,
    filters: Annotated[list[Any] | None, Body(None, embed=True)] = None,
    order_by: Annotated[str | None, Body(None, embed=True)] = None,
    order: Annotated[str, Body("asc", embed=True)] = "asc",
    fields: Annotated[list[str] | None, Body(None, embed=True)] = None,
    include: Annotated[list[str] | None, Body(None, embed=True)] = None,
    limit: Annotated[
        int, Body(limits.RECORD_DEFAULT_LIMIT, embed=True)
    ] = limits.RECORD_DEFAULT_LIMIT,
    cursor: Annotated[str | None, Body(None, embed=True)] = None,
    include_archived: Annotated[Flag, Body(False, embed=True)] = False,
    q: Annotated[str | None, Body(None, embed=True)] = None,
    fit: Annotated[Flag, Body(False, embed=True)] = False,
) -> RecordFindResponse:
    """Find records of a type, as compact rows."""
    found = await record_reads.find_records(
        agg,
        project_id,
        type_name,
        record_id=record_id,
        filters=_filters(filters),
        order_by=order_by,
        order=order,
        fields=fields,
        include=include or (),
        limit=limit,
        cursor=cursor,
        include_archived=read_flag(include_archived, "include_archived", False),
        q=q,
        fit=read_flag(fit, "fit", False),
    )
    return RecordFindResponse(**found)


@router.post(
    "",
    expose_as_mcp_tool=True,
    summary="Write record",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "Create or change one record. values is a patch: a null clears a field. Pass record_id "
        "to update by id, or upsert=true to create-or-update on the type's unique key (no "
        "duplicates). Returns {record, created, violations}; a rule break comes back as a "
        "422 listing every error with path, rule, expected, received and options. "
        "expected_updated_at (the record's updated_at you read) makes a change made since a 409. "
        "idempotency_key: a retry answers the first write."
    ),
    dependencies=[needs_scope("write")],
)
async def write_record(
    request: Request,
    agg: Agg,
    project_id: Annotated[str, Body(embed=True)],
    type_name: Annotated[str, Body(embed=True)],
    values: Annotated[dict[str, Any], Body(embed=True)],
    record_id: Annotated[str | None, Body(None, embed=True)] = None,
    upsert: Annotated[Flag, Body(False, embed=True)] = False,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> RecordWriteResponse:
    """Write a record; a repeated ``idempotency_key`` answers the first write and writes nothing."""
    expected_text, from_header = expected_version(request, expected_updated_at)
    upserting = read_flag(upsert, "upsert", False)

    async def write() -> RecordWriteResponse:
        result = await records.write_record(
            agg,
            project_id,
            type_name,
            values,
            record_id=record_id,
            upsert=upserting,
            author=current_author(),
            expected_updated_at=parse_expected(expected_text),
        )
        return RecordWriteResponse(
            record=record_reads.record_view(result.record),
            created=result.created,
            violations=[RecordErrorResponse.model_validate(v) for v in result.violations],
        )

    async with version_checked(from_header):
        written = await create_once(
            agg,
            RecordWriteResponse,
            kind="record_write",
            key=request_idempotency_key(request, idempotency_key),
            fields={
                "project_id": project_id,
                "type_name": type_name,
                "values": values,
                "record_id": record_id,
                "upsert": upserting,
                "expected_updated_at": expected_text,
            },
            create=write,
            id_of=lambda w: str(w.record["id"]),
        )
    if written.created:
        answer_created(record_url(str(written.record["id"])))
    send_etag(str(written.record["updated_at"]))
    return written


@router.post(
    "/bulk",
    expose_as_mcp_tool=True,
    summary="Bulk change records",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "One action on up to 1000 records of a type, by ids or by filters/q as find_records: "
        "set_field (value null clears), archive, restore, delete (one still referenced is "
        "skipped). A result per record: previous, or error {code, message, details}."
    ),
    dependencies=[needs_scope("write")],
)
async def bulk_records(
    request: Request,
    agg: Agg,
    project_id: Annotated[str, Body(embed=True)],
    type_name: Annotated[str, Body(embed=True)],
    action: Annotated[record_bulk.BulkAction, Body(embed=True)],
    ids: Annotated[list[str] | None, Body(None, embed=True)] = None,
    filters: Annotated[list[Any] | None, Body(None, embed=True)] = None,
    q: Annotated[str | None, Body(None, embed=True)] = None,
    include_archived: Annotated[Flag, Body(False, embed=True)] = False,
    field: Annotated[str | None, Body(None, embed=True)] = None,
    value: Annotated[Any, Body(None, embed=True)] = None,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> BulkResultResponse:
    """One action on many records; a result per record, the refused ones left as they were."""
    archived = read_flag(include_archived, "include_archived", False)

    async def run() -> BulkResultResponse:
        result = await record_bulk.bulk_records(
            agg,
            project_id,
            type_name,
            action,
            ids=ids,
            filters=_filters(filters) if filters is not None else None,
            q=q,
            include_archived=archived,
            field=field,
            value=value,
            author=current_author(),
        )
        return serialize_bulk_result(result)

    return await create_once(
        agg,
        BulkResultResponse,
        kind="record_bulk",
        key=request_idempotency_key(request, idempotency_key),
        fields={
            "project_id": project_id,
            "type_name": type_name,
            "action": action,
            "ids": ids,
            "filters": filters,
            "q": q,
            "include_archived": archived,
            "field": field,
            "value": value,
        },
        create=run,
        id_of=lambda _: f"{project_id}/{type_name}",
    )


@router.get("/{record_id}")
async def get_record(agg: Agg, record_id: str) -> RecordPageResponse:
    """One record with its type, resolved references, what points at it, links and violations."""
    page = await record_pages.record_page(agg, record_id)
    send_etag(str(page["record"]["updated_at"]))
    return RecordPageResponse.model_validate(page)


@router.get("/{record_id}/history")
async def get_record_history(
    agg: Agg, record_id: str, limit: int = 50, cursor: str | None = None
) -> RecordHistoryResponse:
    """Who changed which field of a record from what to what, and when; newest first."""
    page = await record_changes.list_record_changes(agg, record_id, limit=limit, cursor=cursor)
    return RecordHistoryResponse.model_validate(
        {
            "record_id": record_id,
            "items": page.items,
            "next_cursor": page.next_cursor,
            "limit": page.limit,
        }
    )


def _answered(record: dict[str, Any]) -> RecordResponse:
    send_etag(str(record["updated_at"]))
    return RecordResponse.model_validate(record_reads.record_view(record))


async def _archived(
    agg: Agg, request: Request, record_id: str, archived: bool, expected: str | None
) -> RecordResponse:
    expected_text, from_header = expected_version(request, expected)
    async with version_checked(from_header):
        record = await records.archive_record(
            agg, record_id, archived, expected_updated_at=parse_expected(expected_text)
        )
    return _answered(record)


@router.post("/{record_id}/archive", dependencies=[needs_scope("write")])
async def archive_record(
    request: Request,
    agg: Agg,
    record_id: str,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> RecordResponse:
    """Hide a record from default reads; references to it stay valid. ``expected_updated_at``
    (or If-Match) makes a change made since a 409."""
    return await _archived(agg, request, record_id, True, expected_updated_at)


@router.post("/{record_id}/restore", dependencies=[needs_scope("write")])
async def restore_record(
    request: Request,
    agg: Agg,
    record_id: str,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> RecordResponse:
    """Bring an archived record back."""
    return await _archived(agg, request, record_id, False, expected_updated_at)


@router.delete("/{record_id}", dependencies=[needs_scope("write")], status_code=204)
async def delete_record(agg: Agg, record_id: str) -> None:
    """Delete a record; one that others point at is refused, with its dependents named."""
    await records.delete_record(agg, record_id)


__all__ = ["router", "routers", "ui_routers"]
