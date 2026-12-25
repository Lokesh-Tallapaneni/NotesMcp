"""What the record pages read: every project's types, and one record with its context."""

from __future__ import annotations

import asyncio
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
from notesmcp.services.record_types import summaries_of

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
    # Every project's types and counts in one read each, however many projects there are.
    project_ids = await agg.cache.records.list_record_type_projects()
    found = {str(p["id"]): p for p in await agg.cache.get_project_rows_by_ids(project_ids)}
    live = [p for p in project_ids if p in found and not found[p]["archived"]]
    all_types, counts, broken = await asyncio.gather(
        agg.cache.records.list_record_types_of(live),
        agg.cache.records.count_records_of(live),
        agg.cache.records.count_violations_of(live),
    )
    by_project: dict[str, list[dict[str, Any]]] = {p: [] for p in live}
    for row in all_types:
        by_project[row["project_id"]].append(row)
    projects: list[dict[str, Any]] = []
    for project_id in live:
        rows = by_project[project_id]
        summaries = summaries_of(rows, counts, broken)
        types = [{**entry, "mode": row["mode"]} for entry, row in zip(summaries, rows, strict=True)]
        projects.append({"id": project_id, "name": found[project_id]["name"], "types": types})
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
    # Projects in their listed order, each one's types in creation order: the order rows come in.
    project_ids = await agg.cache.records.list_record_type_projects()
    projects = {str(p["id"]): p for p in await agg.cache.get_project_rows_by_ids(project_ids)}
    live = [p for p in project_ids if p in projects and not projects[p]["archived"]]
    place = {p: n for n, p in enumerate(live)}
    types = sorted(
        await agg.cache.records.list_record_types_of(live), key=lambda t: place[t["project_id"]]
    )
    definitions = {t["id"]: RecordTypeDef.from_json(t["schema"]) for t in types}
    searches = [
        (t["id"], names)
        for t in types
        if (names := [f.name for f in definitions[t["id"]].fields if f.kind in TEXT_KINDS])
    ]
    # One search over every type with text fields, paged across them.
    found, total = await agg.cache.records.search_records_of_types(
        searches, words, limit=size, offset=start
    )
    by_id = {t["id"]: t for t in types}
    reader = RecordReader(agg, definitions, {t["id"]: t["name"] for t in types})
    rows: list[dict[str, Any]] = []
    for record in found:
        kind = by_id[record["type_id"]]
        project = projects[kind["project_id"]]
        rows.append(
            {
                "id": record["id"],
                "title": await reader.title(record),
                "type": kind["name"],
                "project": {"id": kind["project_id"], "name": project["name"]},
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
        "record": record_view(record, definition),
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
