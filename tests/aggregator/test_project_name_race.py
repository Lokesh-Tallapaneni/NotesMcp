"""Two requests that claim one project name at the same moment cannot both win."""

from __future__ import annotations

import asyncio

import pytest

from notesmcp.core.errors import ConflictError
from tests.web.conftest import _build_aggregator


@pytest.mark.parametrize("trial", range(5))
async def test_two_creates_of_one_name_leave_one_project(trial: int) -> None:
    svc = await _build_aggregator()
    results = await asyncio.gather(
        svc.create_project("Billing"), svc.create_project("Billing"), return_exceptions=True
    )
    assert sum(isinstance(r, ConflictError) for r in results) == 1
    names = [r["name"] for r in await svc.cache.list_project_rows() if not r["archived"]]
    assert names.count("Billing") == 1


async def test_a_create_and_a_rename_to_the_same_name_leave_one_project() -> None:
    svc = await _build_aggregator()
    other = await svc.create_project("Other")
    results = await asyncio.gather(
        svc.create_project("Billing"),
        svc.update_project(other.id, name="Billing"),
        return_exceptions=True,
    )
    assert sum(isinstance(r, ConflictError) for r in results) == 1
    names = [r["name"] for r in await svc.cache.list_project_rows() if not r["archived"]]
    assert names.count("Billing") == 1


async def test_a_create_with_an_idempotency_key_does_not_deadlock() -> None:
    svc = await _build_aggregator()
    first = await asyncio.wait_for(svc.create_project("Keyed", idempotency_key="k-1"), timeout=5)
    again = await asyncio.wait_for(svc.create_project("Keyed", idempotency_key="k-1"), timeout=5)
    assert first.id == again.id


async def test_two_moves_into_one_parent_with_the_same_name_leave_one() -> None:
    svc = await _build_aggregator()
    parent = await svc.create_project("Parent")
    a = await svc.create_project("Same")
    sub = await svc.create_project("Holder")
    b = await svc.create_project("Same", sub.id)
    results = await asyncio.gather(
        svc.update_project(a.id, parent_id=parent.id),
        svc.update_project(b.id, parent_id=parent.id),
        return_exceptions=True,
    )
    assert sum(isinstance(r, ConflictError) for r in results) == 1
