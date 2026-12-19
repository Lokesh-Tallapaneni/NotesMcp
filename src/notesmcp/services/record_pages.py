"""What the record pages read: every project's types, and one record with its context."""

from __future__ import annotations

from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotFoundError
from notesmcp.core.records import TEXT_KINDS, RecordTypeDef
from notesmcp.services.pagination import (
    PageFields,
    clip_limit,
    offset_cursor,
    query_fingerprint,
    read_offset_cursor,
)
from notesmcp.services.record_reader import RecordReader, is_reference
from notesmcp.services.record_reads import record_view
from notesmcp.services.record_types import summarize_types

REFERRERS_SHOWN = 10


class RecordOverview(TypedDict):
    projects: list[dict[str, Any]]


class RecordSearch(PageFields):
    items: list[dict[str, Any]]
    total: int


class RecordPage(TypedDict):
    id: str
    project: dict[str, str]
    type: dict[str, Any]
    title: str
    record: dict[str, Any]
    references: dict[str, list[dict[str, Any]]]
    referenced_by: list[dict[str, Any]]
    links: list[dict[str, Any]]
    violations: list[dict[str, Any]]


async def overview(agg: AggregatorService) -> RecordOverview:
    """Each project that has record types, with its types in the short form and their mode."""
    projects: list[dict[str, Any]] = []
    for project_id in await agg.cache.records.list_record_type_projects():
        project = await agg.cache.get_project_row(project_id)
        if project is None or project["archived"]:
            continue
        rows = await agg.cache.records.list_record_types(project_id)
        summaries = await summarize_types(agg, project_id, rows)
        types = [{**entry, "mode": row["mode"]} for entry, row in zip(summaries, rows, strict=True)]
        projects.append({"id": project_id, "name": project["name"], "types": types})
    projects.sort(key=lambda p: str(p["name"]).lower())
    return {"projects": projects}


async def search_records(
    agg: AggregatorService, text: str, limit: int = 10, cursor: str | None = None
) -> RecordSearch:
    """Records of every project whose text fields contain the words, type by type."""
    size = clip_limit(limit, 50)
    words = text.strip()
    query = query_fingerprint("record_search", words)
    start = read_offset_cursor(cursor, query)
    if not words:
        return {"total": 0, "limit": size, "next_cursor": None, "items": []}
    rows: list[dict[str, Any]] = []
    total = 0
    # Records before this page: whole types are skipped by their count, never read again.
    skip = start
    for project_id in await agg.cache.records.list_record_type_projects():
        project = await agg.cache.get_project_row(project_id)
        if project is None or project["archived"]:
            continue
        for type_row in await agg.cache.records.list_record_types(project_id):
            definition = RecordTypeDef.from_json(type_row["schema"])
            names = [f.name for f in definition.fields if f.kind in TEXT_KINDS]
            if not names:
                continue
            found, count = await agg.cache.records.list_records(
                type_row["id"],
                filters=[],
                sort=None,
                limit=max(size - len(rows), 0),
                offset=skip,
                include_archived=False,
                search=(words, names),
            )
            total += count
            skip = max(skip - count, 0)
            reader = RecordReader(
                agg, {type_row["id"]: definition}, {type_row["id"]: type_row["name"]}
            )
            for record in found:
                if len(rows) < size:
                    rows.append(
                        {
                            "id": record["id"],
                            "title": await reader.title(record),
                            "type": type_row["name"],
                            "project": {"id": project_id, "name": project["name"]},
                        }
                    )
    end = start + len(rows)
    return {
        "total": total,
        "limit": size,
        "next_cursor": offset_cursor(end, query) if total > end else None,
        "items": rows,
    }


async def record_page(agg: AggregatorService, record_id: str) -> RecordPage:
    """One record with its type, resolved references, what points at it, links and violations."""
    record = await agg.cache.records.get_record(record_id)
    type_row = await agg.cache.records.get_record_type(record["type_id"]) if record else None
    if record is None or type_row is None:
        raise NotFoundError(f"record not found: {record_id}")
    definition = RecordTypeDef.from_json(type_row["schema"])
    project = await agg.cache.get_project_row(record["project_id"])
    reader = RecordReader(agg, {type_row["id"]: definition}, {type_row["id"]: type_row["name"]})
    return {
        "id": record_id,
        "project": {"id": record["project_id"], "name": project["name"] if project else ""},
        "type": {
            "name": type_row["name"],
            "purpose": type_row["purpose"],
            "version": type_row["version"],
            "mode": type_row["mode"],
            "archived": type_row["archived"],
            "key_fields": list(definition.key_fields),
            "summary_fields": list(definition.summary_fields),
            "shown_fields": list(definition.shown_fields()),
            "fields": definition.to_json()["fields"],
        },
        "title": await reader.title(record),
        "record": record_view(record),
        "references": await _references(agg, reader, definition, record),
        "referenced_by": await _referenced_by(agg, reader, record_id),
        "links": await _links(agg, record_id),
        "violations": await agg.cache.records.get_record_violations(record_id),
    }


async def _references(
    agg: AggregatorService, reader: RecordReader, definition: RecordTypeDef, record: dict[str, Any]
) -> dict[str, list[dict[str, Any]]]:
    pointed: dict[str, list[str]] = {}
    for field in definition.fields:
        if is_reference(field):
            value = record["data"].get(field.name)
            ids = value if isinstance(value, list) else [value]
            pointed[field.name] = [i for i in ids if isinstance(i, str)]
    await reader.prefetch([i for ids in pointed.values() for i in ids])
    found: dict[str, list[dict[str, Any]]] = {}
    for name, ids in pointed.items():
        entries = []
        for target_id in ids:
            target = await reader.record(target_id)
            if target is None:
                continue
            await reader.definition(target["type_id"])
            entries.append(
                {
                    "id": target_id,
                    "title": await reader.title(target),
                    "type": reader.type_names.get(target["type_id"], ""),
                    "archived": bool(target["archived"]),
                }
            )
        found[name] = entries
    return found


async def _referenced_by(
    agg: AggregatorService, reader: RecordReader, record_id: str
) -> list[dict[str, Any]]:
    groups = []
    for group in await agg.cache.records.count_referrers_by_field(record_id):
        await reader.definition(group["type_id"])
        rows, _ = await agg.cache.records.list_referrers(
            record_id,
            limit=REFERRERS_SHOWN,
            include_archived=False,
            type_id=group["type_id"],
            field=group["field"],
        )
        await reader.prefetch([row["record_id"] for row in rows])
        groups.append(
            {
                "type": reader.type_names.get(group["type_id"], ""),
                "field": group["field"],
                "count": group["count"],
                "items": [
                    {"id": row["record_id"], "title": await reader.title_of(row["record_id"])}
                    for row in rows
                ],
            }
        )
    return groups


async def _links(agg: AggregatorService, record_id: str) -> list[dict[str, str]]:
    found = await agg.cache.records.list_record_item_links(record_id)
    rows = await agg.cache.get_item_rows_by_ids([link["item_id"] for link in found])
    titles = {str(row["id"]): str(row["title"]) for row in rows}
    return [
        {
            "item_id": link["item_id"],
            "title": titles[link["item_id"]],
            "link_type": link["link_type"],
        }
        for link in found
        if link["item_id"] in titles
    ]
