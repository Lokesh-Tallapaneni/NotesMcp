"""Keyed actions wait only for the same key, never for each other (S6-04).

One server-wide lock was held across a keyed bulk run (up to 50 s of provider calls), so a
phone and an agent sending unrelated keyed actions waited for each other.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator.service import AggregatorService
from tests.aggregator.test_new_tag_race import _service


@pytest.fixture
async def svc() -> AsyncIterator[AggregatorService]:
    service = await _service()
    yield service
    await service.close()


async def test_two_keyed_actions_with_different_keys_run_side_by_side(
    svc: AggregatorService,
) -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def slow() -> tuple[str, str]:
        started.set()
        await release.wait()
        return "a", '{"done": "a"}'

    async def quick() -> tuple[str, str]:
        return "b", '{"done": "b"}'

    first = asyncio.create_task(svc.run_once_at_least("bulk", "key-a", {"n": 1}, slow))
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        answer = await asyncio.wait_for(
            svc.run_once_at_least("bulk", "key-b", {"n": 2}, quick), timeout=2
        )
        assert answer == '{"done": "b"}'
    finally:
        release.set()
    assert await first == '{"done": "a"}'


async def test_the_same_key_still_runs_once(svc: AggregatorService) -> None:
    runs: list[int] = []
    release = asyncio.Event()

    async def run() -> tuple[str, str]:
        runs.append(1)
        await release.wait()
        return "x", '{"n": 1}'

    both = asyncio.gather(
        svc.run_once_at_least("bulk", "same", {"n": 1}, run),
        svc.run_once_at_least("bulk", "same", {"n": 1}, run),
    )
    await asyncio.sleep(0.05)
    release.set()
    assert await both == ['{"n": 1}', '{"n": 1}'] and runs == [1]
