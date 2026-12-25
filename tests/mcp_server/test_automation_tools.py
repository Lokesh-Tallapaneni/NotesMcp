"""An agent drafts an automation over MCP the way "describe it in plain words" works."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.ids import ItemId
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import automation_channels as channels
from notesmcp.services import automations
from tests.aggregator.test_outbound_webhooks import _service
from tests.mcp_server._helpers import McpToolError, make_server, mcp_call

AGENT = Actor(prefix="nmk_drafter", label="drafter", scope="write", kind="agent")


async def _setup() -> tuple[Any, Any, str]:
    svc = await _service()  # with a master key, so a channel can keep secrets
    server = await make_server(svc)
    channel, _ = await channels.save_channel(
        svc, channel_id=None, name="Phone", preset="generic", url="http://127.0.0.1:8099/hook"
    )
    return svc, server, channel.id


async def test_an_agent_drafts_backtests_and_saves_an_automation_a_person_turns_on() -> None:
    svc, server, channel_id = await _setup()
    for title in ("Pay rent", "File taxes"):
        item = await svc.add_item(title=title, is_task=True)
        await svc.mark_done(ItemId(item.id))
    with acting_as(AGENT):
        catalog = await mcp_call(server, "automation_catalog")
        assert "item.completed" in {t["name"] for t in catalog["triggers"]}
        assert {c["id"] for c in catalog["channels"]} == {channel_id}
        rule = {
            "events": ["item.completed"],
            "message": "Done: {{ item.title }}",
            "channel_id": channel_id,
        }
        tried = await mcp_call(server, "try_automation", mode="backtest", days=7, **rule)
        assert tried["matched"] == 2
        assert [s["message"] for s in tried["samples"]] == ["Done: File taxes", "Done: Pay rent"]
        draft = await mcp_call(server, "write_automation", name="Tell me when done", **rule)
        assert draft["enabled"] is False and draft["created_by"] == "agent:drafter"
        with pytest.raises(McpToolError) as refused:
            await mcp_call(server, "write_automation", name="On please", enabled=True, **rule)
        assert "person" in refused.value.message
        found = await mcp_call(server, "find_automations")
        assert [a["name"] for a in found["items"]] == ["Tell me when done"]
    live = await automations.set_enabled(svc, draft["id"], True, seen=draft["updated_at"])
    assert live.enabled


async def test_an_agents_preview_over_mcp_shows_the_message_but_no_request() -> None:
    svc, server, _ = await _setup()
    channel, _ = await channels.save_channel(
        svc,
        channel_id=None,
        name="Keyed",
        preset="generic",
        url="http://127.0.0.1:8099/hook?key={{ secrets.key }}",
        secret_values_given={"key": "hush-hush"},
    )
    item = await svc.add_item(title="Shown", is_task=True)
    await svc.mark_done(ItemId(item.id))
    with acting_as(AGENT):
        tried = await mcp_call(
            server, "try_automation", mode="preview", events=["item.completed"],
            message="{{ item.title }}", channel_id=channel.id,
        )  # fmt: skip
    assert tried["real_event"] is True and tried["preview"]["message"] == "Shown"
    # An agent sees the message, never the channel's request (a person's token may be typed in).
    assert "hush-hush" not in str(tried) and tried["preview"]["request"] is None
