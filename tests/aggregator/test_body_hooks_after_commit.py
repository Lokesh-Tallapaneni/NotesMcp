"""Body hooks run once the write is stored, not while it holds the database writer (S6-03).

wikilinks_on_write parses Markdown for up to 30 s; on the keyed create path (an item created
with an idempotency key) it ran inside the writer transaction, so every other write waited.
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


async def test_a_slow_body_hook_on_a_keyed_create_holds_no_other_write(
    svc: AggregatorService,
) -> None:
    running, release = asyncio.Event(), asyncio.Event()
    seen: list[str] = []

    async def slow_hook(event: object) -> None:
        seen.append(type(event).__name__)
        running.set()
        await release.wait()

    svc._writes._body_hooks = slow_hook  # type: ignore[method-assign]
    creating = asyncio.create_task(
        svc.add_item(title="Note", body="see [[Other]]", idempotency_key="key-1")
    )
    try:
        await asyncio.wait_for(running.wait(), timeout=10)
        # Another write while the hook runs: it must not wait for the hook.
        await asyncio.wait_for(svc.cache.set_app_setting("probe", "1"), timeout=2)
    finally:
        release.set()
    item = await creating
    assert seen == ["BodyChanged"] and (await svc.get_item(item.id)).item.body == "see [[Other]]"


async def test_a_cancelled_caller_does_not_cut_the_body_hooks_of_a_committed_write(
    svc: AggregatorService,
) -> None:
    """The keyed create commits the item and its replay key, then runs the body hooks. A caller
    cancelled meanwhile cut the hook short, and a retry with the same key only replays the
    answer: the saved body kept no links (CodeRabbit on #241). Once committed, the hooks finish."""
    running, release = asyncio.Event(), asyncio.Event()
    finished: list[bool] = []

    async def slow_hook(event: object) -> None:
        running.set()
        await release.wait()
        finished.append(True)

    svc._writes._body_hooks = slow_hook  # type: ignore[method-assign]
    creating = asyncio.create_task(
        svc.add_item(title="Note", body="see [[Other]]", idempotency_key="key-2")
    )
    await asyncio.wait_for(running.wait(), timeout=10)
    creating.cancel()
    await asyncio.sleep(0)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await creating
    assert finished == [True]
