"""Record pages: the types overview, a type's table, a type's schema editor and one record."""

from __future__ import annotations

from veloce import APIRouter, Request, Response

from notesmcp.web.pages._render import render_page

router = APIRouter(tags=["pages"])

NEW_TYPE = "_new"


def _page(request: Request, title: str, view: str, **hooks: str) -> Response:
    return render_page(request, "recordspage.html", title, "records", view=view, hooks=hooks)


@router.get("/records")
async def records_page(request: Request) -> Response:
    return _page(request, "Records", "types")


@router.get("/records/{project_id}/{type_name}")
async def record_table_page(request: Request, project_id: str, type_name: str) -> Response:
    return _page(request, type_name, "table", project=project_id, type=type_name)


@router.get("/records/{project_id}/{type_name}/schema")
async def record_schema_page(request: Request, project_id: str, type_name: str) -> Response:
    name = "" if type_name == NEW_TYPE else type_name
    return _page(request, name or "New record type", "schema", project=project_id, type=name)


@router.get("/record/{record_id}")
async def record_page(request: Request, record_id: str) -> Response:
    return _page(request, "Record", "record", record=record_id)


__all__ = ["router"]
