"""Review and Records join the navigation once they have something in them; Agents is always there,
since it is where the first agent is added."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.security import api_keys
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import nav, record_types
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _in_use(agg: AggregatorService) -> list[str]:
    return (await nav.nav_counts(agg))["pages_in_use"]


async def test_a_new_workspace_shows_agents_only(agg: AggregatorService) -> None:
    await agg.add_item(title="my own task", is_task=True)
    await api_keys.mint(agg.cache, label="phone", kind="person", scope="admin")
    assert await _in_use(agg) == ["agents"]


async def test_a_connected_agent_brings_review(agg: AggregatorService) -> None:
    await api_keys.mint(agg.cache, label="claude-laptop")
    assert await _in_use(agg) == ["agents", "review"]


async def test_a_revoked_agent_leaves_review_once_it_changed_something(
    agg: AggregatorService,
) -> None:
    key = await api_keys.mint(agg.cache, label="claude-laptop")
    item = await agg.add_item(title="mine", is_task=True)
    with acting_as(Actor(prefix=key.prefix, label="claude-laptop", scope="write")):
        await agg.update_item(item.id, title="edited by an agent")
    await api_keys.revoke(agg.cache, prefix=key.prefix)
    assert await _in_use(agg) == ["agents", "review"]


async def test_a_record_type_brings_records(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Hiring")).id)
    await record_types.define_type(agg, project, job_types()["Company"], author="me")
    assert await _in_use(agg) == ["agents", "records"]
