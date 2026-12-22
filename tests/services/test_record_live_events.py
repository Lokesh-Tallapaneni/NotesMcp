"""Record and type writes tell open pages through the live stream, fenced by project (WEB-204)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.fence import Fence
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_bulk, record_types, records
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _drain(queue: asyncio.Queue[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    while not queue.empty():
        out.append(queue.get_nowait())
    return [e for e in out if e["type"] == "record_changed"]


def _company() -> RecordTypeDef:
    return RecordTypeDef(name="Company", purpose="", fields=(FieldDef("name", FieldKind.TEXT),))


async def test_each_record_and_type_write_announces_its_project(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Sales")).id)
    async with agg.subscribe_events() as queue:
        await record_types.define_type(agg, project, _company(), author="t")
        made = await records.write_record(agg, project, "Company", {"name": "Acme"}, author="t")
        rid = str(made.record["id"])
        await records.archive_record(agg, rid, True)
        await records.archive_record(agg, rid, False)
        await record_bulk.bulk_records(
            agg, project, "Company", "set_field", ids=[rid], field="name", value="B", author="t"
        )
        await records.delete_record(agg, rid)
        events = _drain(queue)
    assert [e.get("record_id") for e in events] == [None, rid, rid, rid, None, rid]
    assert all(e["project_id"] == project for e in events)


async def test_a_refused_write_announces_nothing(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Sales")).id)
    await record_types.define_type(agg, project, _company(), author="t")
    async with agg.subscribe_events() as queue:
        with pytest.raises(Exception, match="not found"):
            await records.write_record(agg, project, "Nope", {"name": "x"}, author="t")
        assert _drain(queue) == []


async def test_a_fenced_key_hears_only_its_own_projects(agg: AggregatorService) -> None:
    mine = str((await agg.create_project("Mine")).id)
    other = str((await agg.create_project("Other")).id)
    fence = Fence(roots=((mine, "read"),), read=frozenset({mine}), write=frozenset())
    kept = {"type": "record_changed", "project_id": mine, "record_id": "r1"}
    hidden = {"type": "record_changed", "project_id": other, "record_id": "r2"}
    assert await agg.event_for(kept, fence, agent_events=False) == kept
    assert await agg.event_for(hidden, fence, agent_events=False) is None
    assert await agg.event_for(hidden, None, agent_events=False) == hidden
