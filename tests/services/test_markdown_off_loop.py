"""Markdown rendering is CPU-bound: a long body renders on a worker thread, a huge code block
is shown plain, so neither stalls other requests."""

from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.services import items as items_service
from notesmcp.services import markdown
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def test_a_short_code_block_is_highlighted_and_a_huge_one_is_shown_plain() -> None:
    short = markdown.render_markdown("```python\nx = 1\n```")
    huge = markdown.render_markdown("```python\n" + "x = 1\n" * 5000 + "```")
    assert 'class="hl"' in short
    assert 'class="hl"' not in huge and "<pre><code>" in huge


async def test_a_long_item_body_renders_off_the_event_loop(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await agg.add_item(title="Long", body="word " * 2000)
    threads: list[str] = []
    real = markdown.render_markdown

    def spy(*args: Any, **kwargs: Any) -> str:
        threads.append(threading.current_thread().name)
        return real(*args, **kwargs)

    monkeypatch.setattr(markdown, "render_markdown", spy)
    view = await items_service.item_view(agg, str(item.id))
    assert view["rendered_body"].startswith("<p>word")
    assert threads and threads[0] != threading.main_thread().name
