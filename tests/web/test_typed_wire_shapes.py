"""The typed envelopes keep the wire format: a service's answer validates and serializes unchanged.

Each case reads the real service output, checks the HTTP answer equals it (as the loose models that
passed it through produced) and that the model round-trips it to the same JSON.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import BaseModel
from veloce.testclient import AsyncTestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import RecordValidationError
from notesmcp.core.paths import UI_PREFIX
from notesmcp.services import record_history, record_pages, record_reads, record_types, records
from notesmcp.services.tasks import statuses_for
from notesmcp.sources._remote_attachments import remote_attachments
from notesmcp.web.app import create_app
from notesmcp.web.schemas import (
    ErrorResponse,
    ItemsListResponse,
    LinkedItemResponse,
    LinksListResponse,
    RecordFailuresResponse,
    RecordFindResponse,
    RecordOverviewResponse,
    RecordPageResponse,
    RecordTypeDetailResponse,
    RecordTypesResponse,
    RecordViolationsResponse,
    RecordWriteResponse,
    RemoteAttachmentResponse,
)
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
API = "/api/v1"


@dataclass
class World:
    agg: AggregatorService
    http: AsyncTestClient
    project: str
    strict: str
    ids: dict[str, str]


def _json(value: Any) -> Any:
    return json.loads(json.dumps(value))


def _same_wire(model: type[BaseModel], raw: Any) -> None:
    assert model.model_validate(raw).model_dump(mode="json") == _json(raw)


@pytest.fixture
async def world() -> AsyncIterator[World]:
    agg = await _build_aggregator()
    project = str((await agg.create_project("Jobs")).id)
    for name in ("Company", "Contact", "Job"):
        await record_types.define_type(agg, project, job_types("report")[name], author="seed")
    strict = str((await agg.create_project("Strict")).id)
    await record_types.define_type(agg, strict, job_types("enforce")["Company"], author="seed")

    async def put(type_name: str, values: dict[str, Any]) -> str:
        made = await records.write_record(agg, project, type_name, values, author="seed")
        return str(made.record["id"])

    ids = {"google": await put("Company", {"name": "Google", "website": "g.co"})}
    ids["priya"] = await put("Contact", {"name": "Priya", "company": ids["google"]})
    ids["job"] = await put(
        "Job", {"title": "Backend", "company": ids["google"], "status": "maybe", "tags": ["x"]}
    )
    ids["note"] = str((await agg.add_item(title="Interview notes")).id)
    await records.link_record(agg, ids["google"], ids["note"], "related_to")
    async with AsyncTestClient(create_app(service=agg)) as http:
        yield World(agg, http, project, strict, ids)
    await agg.cache.close()


async def test_a_record_page_keeps_its_wire_format(world: World) -> None:
    for key in ("google", "job"):
        raw = await record_pages.record_page(world.agg, world.ids[key])
        answer = (await world.http.get(f"{API}/records/{world.ids[key]}", headers=H)).json()
        assert answer == _json(raw)
        _same_wire(RecordPageResponse, raw)
    google = await record_pages.record_page(world.agg, world.ids["google"])
    assert {g["type"] for g in google["referenced_by"]} == {"Contact", "Job"} and google["links"]
    assert (await record_pages.record_page(world.agg, world.ids["job"]))["violations"]


async def test_a_record_write_keeps_its_wire_format(world: World) -> None:
    body = {
        "project_id": world.project,
        "type_name": "Job",
        "values": {"title": "Frontend", "company": world.ids["google"], "status": "maybe"},
    }
    answer = (await world.http.post(f"{API}/records", json=body, headers=H)).json()
    stored = await world.agg.cache.records.get_record(answer["record"]["id"])
    assert stored is not None
    raw = {
        "record": record_reads.record_view(stored, job_types()["Job"]),
        "created": True,
        "violations": await world.agg.cache.records.get_record_violations(stored["id"]),
    }
    assert raw["violations"] and answer == _json(raw)
    _same_wire(RecordWriteResponse, raw)


async def test_found_records_keep_their_wire_format(world: World) -> None:
    raw = await record_reads.find_records(world.agg, world.project, "Job")
    body = {"project_id": world.project, "type_name": "Job"}
    answer = (await world.http.post(f"{API}/records/find", json=body, headers=H)).json()
    assert answer == _json(raw)
    _same_wire(RecordFindResponse, raw)
    world.agg.settings.records_max_response_chars = 20
    capped = await world.http.post(f"{API}/records/find", json=body, headers=H)
    assert capped.status_code == 422
    assert capped.json()["code"] == "page_too_large"
    _same_wire(ErrorResponse, capped.json())


async def test_violations_and_failures_keep_their_wire_format(world: World) -> None:
    raw = await record_history.list_violations(world.agg, world.project, "Job")
    query = f"project_id={world.project}&type_name=Job"
    answer = (await world.http.get(f"{API}/record-history/violations?{query}", headers=H)).json()
    assert raw["items"] and answer == _json(raw)
    _same_wire(RecordViolationsResponse, raw)
    for values in ({"name": 5}, {"name": "x" * 70_000}):
        with pytest.raises(RecordValidationError):
            await records.write_record(world.agg, world.strict, "Company", values, author="a")
    failures = await record_history.list_failures(world.agg, world.strict)
    assert {e["payload"]["clipped"] for e in failures["items"]} == {True, False}
    path = f"{API}/record-history/failures?project_id={world.strict}"
    assert (await world.http.get(path, headers=H)).json() == _json(failures)
    _same_wire(RecordFailuresResponse, failures)


async def test_record_types_keep_their_wire_format(world: World) -> None:
    brief = await record_types.describe_types(world.agg, world.project)
    assert any("violations" in t for t in brief["types"])
    answer = (await world.http.get(f"{API}/record-types?project_id={world.project}")).json()
    page = {"items": brief["types"], "next_cursor": None, "limit": 3, "total": 3}
    assert answer == _json(page)
    _same_wire(RecordTypesResponse, page)
    detail = await record_types.describe_type(world.agg, world.project, "Job")
    _same_wire(RecordTypeDetailResponse, detail)
    overview = await record_pages.overview(world.agg)
    assert (await world.http.get(f"{UI_PREFIX}/record-types/overview")).json() == _json(overview)
    _same_wire(RecordOverviewResponse, overview)


async def test_find_items_statuses_keep_their_wire_format(world: World) -> None:
    task = str((await world.agg.add_item(title="Ship it", is_task=True)).id)
    answer = (
        await world.http.get(f"{API}/queries/find-items?with_status=true&is_task=true")
    ).json()
    raw = await statuses_for(world.agg, [task])
    assert answer["statuses"] == _json(raw)
    _same_wire(ItemsListResponse, answer)


async def test_links_keep_their_wire_format_and_allow_a_missing_other_item(world: World) -> None:
    other = str((await world.agg.add_item(title="Design")).id)
    body = {"from_item_id": world.ids["note"], "to_item_id": other}
    await world.http.post(f"{API}/links", json=body, headers=H)
    raw = await world.agg.list_links(world.ids["note"])
    answer = (await world.http.get(f"{API}/items/{world.ids['note']}/links")).json()
    assert answer["items"] == [{**row, "direction": "outgoing"} for row in _json(raw["outgoing"])]
    _same_wire(LinksListResponse, answer)
    gone = {
        **raw["outgoing"][0],
        "direction": "outgoing",
        "item_title": None,
        "item_source": None,
        "item_is_task": None,
        "item_done": None,
    }
    _same_wire(LinkedItemResponse, gone)


@pytest.mark.parametrize(
    ("source", "payload"),
    [
        (
            "azure",
            {
                "relations": [
                    {
                        "rel": "AttachedFile",
                        "url": "https://dev.azure.com/a/_apis/wit/attachments/"
                        "0f8fad5b-d9cb-469f-a165-70867728950e?fileName=spec.pdf",
                        "attributes": {"name": "spec.pdf", "resourceSize": 1024},
                    }
                ]
            },
        ),
        (
            "notion",
            {
                "properties": {
                    "Files": {
                        "type": "files",
                        "files": [
                            {"type": "external", "name": "a.png", "external": {"url": "https://x"}}
                        ],
                    }
                }
            },
        ),
    ],
)
def test_remote_attachments_keep_their_wire_format(source: str, payload: dict[str, Any]) -> None:
    (found,) = remote_attachments(source, payload)
    assert found["from"] == source
    _same_wire(RemoteAttachmentResponse, found)


@pytest.mark.parametrize(
    "body",
    [
        {"code": "too_many_subscribers", "message": "cap reached", "details": {"max": 32}},
        {"code": "webhook_too_large", "message": "over 5 bytes", "details": {"limit_bytes": 5}},
        {"code": "webhook_secret_required", "message": "set it", "details": {"source": "github"}},
        {"code": "source_not_configured", "message": "azure source not configured", "details": {}},
    ],
)
def test_the_error_shape_covers_every_error_branch(body: dict[str, Any]) -> None:
    _same_wire(ErrorResponse, body)
