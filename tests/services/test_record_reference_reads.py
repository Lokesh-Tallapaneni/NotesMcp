"""Checking a record's references reads the same number of times however many it has."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.services import record_types, records
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _reads_while(agg: AggregatorService, write: Any) -> int:
    """How many reads (query and fetch_one) the record store runs during ``write``."""
    db = agg.cache.records._db
    real_query, real_one = db.query, db.fetch_one
    count = 0

    def query(sql: str, params: Any = ()) -> Any:
        nonlocal count
        count += 1
        return real_query(sql, params)

    async def fetch_one(sql: str, params: Any = ()) -> Any:
        nonlocal count
        count += 1
        return await real_one(sql, params)

    db.query, db.fetch_one = query, fetch_one
    try:
        await write
    finally:
        db.query, db.fetch_one = real_query, real_one
    return count


async def test_more_references_cost_no_more_reads(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Jobs")).id)
    for type_name in ("Company", "Contact", "Job"):
        await record_types.define_type(agg, project, job_types()[type_name], author=AUTHOR)

    async def made(type_name: str, values: dict[str, Any]) -> str:
        done = await records.write_record(agg, project, type_name, values, author=AUTHOR)
        return str(done.record["id"])

    company = await made("Company", {"name": "Google"})
    contacts = [await made("Contact", {"name": f"Person {n}"}) for n in range(5)]

    def job(title: str, people: list[str]) -> Any:
        values = {"title": title, "company": company, "contacts": people}
        return records.write_record(agg, project, "Job", values, author=AUTHOR)

    one = await _reads_while(agg, job("One contact", contacts[:1]))
    five = await _reads_while(agg, job("Five contacts", contacts))
    assert five == one
