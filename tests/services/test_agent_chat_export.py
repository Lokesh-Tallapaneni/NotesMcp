"""A chat exported as Markdown keeps its newest posts and says how many older ones it left out."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.agents import messaging
from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.clock import LocalDay
from notesmcp.services import agent_chat_export
from tests.aggregators import agg_for
from tests.databases import make_cache

LOCAL = messaging.LOOPBACK_PREFIX


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "export.db"))
    await c.open()
    await c.migrate()
    await messaging.register(c, prefix="plan", display_name="Planner")
    yield c
    await c.close()


async def test_a_long_chat_loads_only_the_posts_it_keeps(
    cache: UnifiedCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_chat_export, "EXPORT_MAX_POSTS", 3)
    monkeypatch.setattr(agent_chat_export, "_PAGE", 2)
    wake = WakeRegistry()
    chat_id = ""
    for n in range(7):
        sent = await messaging.send_post(
            cache, wake, from_prefix=LOCAL, to_prefixes=["plan"], body=f"note {n}"
        )
        chat_id = sent.chat_id or ""
    loaded: list[int] = []
    list_posts = cache.agents.list_chat_posts

    async def counted(chat: str, **kw: Any) -> Any:
        page = await list_posts(chat, **kw)
        loaded.append(len(page))
        return page

    monkeypatch.setattr(cache.agents, "list_chat_posts", counted)
    posts, older = await agent_chat_export._posts(cache, chat_id)
    assert (sum(loaded), older) == (3, 4)
    assert [p.body for p in posts] == ["note 4", "note 5", "note 6"]
    text = (await agent_chat_export.export_chat(agg_for(cache), chat_id, local_day=LocalDay())).text
    assert "_The 4 oldest messages are not included._" in text
    assert [f"note {n}" in text for n in range(7)] == [False] * 4 + [True] * 3
