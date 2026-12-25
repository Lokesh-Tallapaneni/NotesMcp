"""Who may see agent chats, and the live events that carry what agents say."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services.agent_chat_access import sees_agent_chats
from tests.databases import make_cache


def _person(scope: str) -> Actor:
    return Actor(prefix=f"nmk_{scope}", label="phone", scope=scope, kind="person")


@pytest.mark.parametrize(
    ("actor", "sees"),
    [
        (None, True),
        (_person("admin"), True),
        (_person("write"), False),
        (_person("read"), False),
        (Actor(prefix="nmk_agent", label="claude", scope="admin"), False),
    ],
    ids=["this-computer", "admin-person", "write-person", "read-person", "agent"],
)
def test_only_a_persons_admin_key_sees_agent_chats(actor: Actor | None, sees: bool) -> None:
    with acting_as(actor):
        assert sees_agent_chats() is sees


@pytest.fixture
async def agg(tmp_path: Path) -> AsyncIterator[AggregatorService]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    yield AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key="visibility-test-key"),
    )
    await cache.close()


PROGRESS: dict[str, Any] = {
    "type": "agent_progress", "agent": "a1", "turn": "t1", "chat": "direct:nmcp_a",
    "text": "running rm -rf build", "thinking": "", "steps": [], "more_steps": 0, "done": False,
}  # fmt: skip


@pytest.mark.parametrize(
    "event",
    [
        PROGRESS,
        {"type": "agent_chat", "chat": "direct:nmcp_a", "change": "post"},
        {"type": "agent_session", "id": "a1", "state": "working"},
        {
            "type": "agent_message",
            "recipient_prefix": "nmcp_b",
            "from_prefix": "nmcp_a",
            "message_id": "m1",
        },
    ],
    ids=["progress", "chat", "session", "message"],
)
async def test_agent_events_reach_only_callers_who_read_chats(
    agg: AggregatorService, event: dict[str, Any]
) -> None:
    assert await agg.event_for(event, None, agent_events=True) == event
    assert await agg.event_for(event, None, agent_events=False) is None


async def test_other_events_reach_callers_who_do_not_read_chats(agg: AggregatorService) -> None:
    event = {"type": "nav_counts"}
    assert await agg.event_for(event, None, agent_events=False) == event


@pytest.mark.parametrize("read", ["summary", "post"])
async def test_the_chat_reads_refuse_a_caller_who_reads_no_chats(
    agg: AggregatorService, read: str
) -> None:
    # Whichever route or tool calls them, not only the routes that check today.
    from notesmcp.core.errors import NotFoundError
    from notesmcp.services.agent_chat_views import get_chat_summary, read_post

    with acting_as(_person("write")), pytest.raises(NotFoundError, match="not available"):
        if read == "summary":
            await get_chat_summary(agg.cache, "direct:nmcp_a")
        else:
            await read_post(agg.cache, "p1")


async def test_a_fenced_key_cannot_delete_a_saved_view(agg: AggregatorService) -> None:
    from notesmcp.core.errors import NotFoundError
    from notesmcp.core.fence import Fence
    from notesmcp.services import saved_views

    view = await saved_views.create_view(agg, saved_views.TASKS, "Mine", {})
    fenced = Actor(
        prefix="nmk_f",
        label="fenced",
        scope="write",
        kind="person",
        fence=Fence(roots=(("p1", "write"),), read=frozenset({"p1"}), write=frozenset({"p1"})),
    )
    with acting_as(fenced), pytest.raises(NotFoundError):
        await saved_views.delete_view(agg, view["id"])
    assert await agg.cache.get_saved_view(view["id"]) is not None


@pytest.mark.parametrize("page", ["agents", "agent", "groups", "group"])
async def test_the_agents_and_groups_pages_refuse_a_key_fenced_to_projects(
    agg: AggregatorService, page: str
) -> None:
    from notesmcp.core.errors import NotFoundError
    from notesmcp.core.fence import Fence
    from notesmcp.services import agent_conversation_views as views

    fenced = Actor(
        prefix="nmk_fenced",
        label="phone",
        scope="admin",
        kind="person",
        fence=Fence(roots=(("p1", "read"),), read=frozenset({"p1"}), write=frozenset()),
    )
    read = {
        "agents": lambda: views.agents_view(agg.cache, None),
        "agent": lambda: views.agent_view(agg.cache, None, "a1"),
        "groups": lambda: views.groups_view(agg.cache, None),
        "group": lambda: views.group_view(agg.cache, None, "grp:1"),
    }[page]
    with acting_as(fenced), pytest.raises(NotFoundError, match="not available"):
        await read()
