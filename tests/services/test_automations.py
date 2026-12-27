"""Automations end to end: channels, the draft rule for agents, delivery, preview and backtest."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.security.scope import Actor, PersonKeyRequiredError, acting_as
from notesmcp.services import automation_channels as channels
from notesmcp.services import automation_delivery as delivery
from notesmcp.services import automations
from tests.aggregator.test_outbound_webhooks import URL, Receiver, _service

AGENT = Actor(prefix="nmk_bot", label="bot", scope="admin", kind="agent")
TOKEN = "s3cr3t-token-value"


@pytest.fixture
async def svc() -> Any:
    service = await _service()
    yield service
    await service.cache.close()


@pytest.fixture
def receiver(monkeypatch: pytest.MonkeyPatch) -> Receiver:
    got = Receiver()
    for module in (channels, delivery):
        real = module.send_request

        async def send(*args: Any, _real: Any = real, **kwargs: Any) -> Any:
            return await _real(*args, **kwargs, transport=httpx.MockTransport(got))

        monkeypatch.setattr(module, "send_request", send)
    return got


async def _channel(svc: AggregatorService, **kw: Any) -> channels.ChannelView:
    view, _ = await channels.save_channel(
        svc,
        channel_id=None,
        name="My hook",
        preset="generic",
        url=URL + "?k={{ secrets.token }}",
        body='{"text": {{ message | tojson }}, "item": {{ item.title | tojson }}}',
        secret_values_given={"token": TOKEN},
        **kw,
    )
    return view


async def _automation(svc: AggregatorService, channel_id: str, **kw: Any) -> Any:
    fields: dict[str, Any] = {
        "automation_id": None,
        "name": "Done",
        "events": ["item.completed"],
        "conditions": {},
        "message": "✅ {{ item.title }} by {{ who.name }}",
        "channel_id": channel_id,
        "enabled": True,
        **kw,
    }
    return await automations.save_automation(svc, **fields)


async def _done(svc: AggregatorService, title: str, **kw: Any) -> str:
    item = await svc.add_item(title=title, is_task=True, **kw)
    await svc.mark_done(ItemId(item.id))
    return str(item.id)


async def test_a_completion_is_sent_with_its_secret_filled_in_only_on_the_wire(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    await _done(svc, "Pay rent")
    assert await delivery.deliver_due(svc, svc.clock()) == 1
    (request,) = receiver.requests
    assert request.url.params["k"] == TOKEN
    # The owner is "You" in a message, as on every page, not the loopback key's label.
    assert json.loads(request.content)["text"] == "✅ Pay rent by You"
    assert request.headers["X-NotesMCP-Delivery"]
    (run,) = await automations.list_runs(svc, automation.id)
    assert run.status == "sent" and TOKEN not in run.request


async def test_an_agents_change_is_signed_with_the_agents_name(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id)
    with acting_as(AGENT):
        await _done(svc, "File taxes")
    assert await delivery.deliver_due(svc, svc.clock()) == 1
    assert json.loads(receiver.requests[0].content)["text"] == "✅ File taxes by bot"


async def test_the_channel_view_never_shows_a_secret(svc: AggregatorService) -> None:
    channel = await _channel(svc)
    assert TOKEN not in json.dumps(channel.__dict__ if hasattr(channel, "__dict__") else
                                   [getattr(channel, f) for f in channel.__slots__])  # fmt: skip
    assert channel.secrets == ("token",)


async def test_a_template_secret_the_channel_does_not_keep_is_refused(
    svc: AggregatorService,
) -> None:
    with pytest.raises(ValidationError) as err:
        await channels.save_channel(
            svc, channel_id=None, name="x", preset="generic", url=URL + "/{{ secrets.gone }}"
        )
    assert err.value.field == "secrets.gone"


async def test_signing_gives_its_secret_once(svc: AggregatorService, receiver: Receiver) -> None:
    view, signing = await channels.save_channel(
        svc, channel_id=None, name="signed", preset="generic", url=URL, sign=True
    )
    assert signing is not None and signing.startswith("whsec_")
    _, again = await channels.save_channel(
        svc, channel_id=view.id, name="signed", preset="generic", url=URL, sign=True
    )
    assert again is None
    await channels.test_channel(svc, view.id)
    assert receiver.requests[0].headers["X-NotesMCP-Signature"].startswith("sha256=")


async def test_an_agent_cannot_add_or_change_a_channel(svc: AggregatorService) -> None:
    with acting_as(AGENT), pytest.raises(PersonKeyRequiredError):
        await _channel(svc)


async def test_an_agent_saves_drafts_only(svc: AggregatorService, receiver: Receiver) -> None:
    channel = await _channel(svc)
    with acting_as(AGENT):
        with pytest.raises(ValidationError) as on:
            await _automation(svc, channel.id)
        assert on.value.field == "enabled"
        draft = await _automation(svc, channel.id, enabled=False)
        assert not draft.enabled and draft.created_by == "agent:bot"
        with pytest.raises(PersonKeyRequiredError):
            await automations.set_enabled(svc, draft.id, True, seen=draft.updated_at)
    live = await automations.set_enabled(svc, draft.id, True, seen=draft.updated_at)
    with acting_as(AGENT), pytest.raises(ValidationError):
        await _automation(svc, channel.id, automation_id=live.id, enabled=False, name="sneaky")
    await _done(svc, "Draft stays quiet")  # nothing in the way of a normal send
    assert await delivery.deliver_due(svc, svc.clock()) == 1


async def test_turning_on_sends_from_now_never_a_backlog(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    off = await _automation(svc, channel.id, enabled=False)
    await _done(svc, "Before")
    await automations.set_enabled(svc, off.id, True, seen=off.updated_at)
    await _done(svc, "After")
    await delivery.deliver_due(svc, svc.clock())
    assert [json.loads(r.content)["item"] for r in receiver.requests] == ["After"]


async def test_conditions_keep_only_matching_events(
    svc: AggregatorService, receiver: Receiver
) -> None:
    home = await svc.create_project("Home")
    work = await svc.create_project("Work")
    channel = await _channel(svc)
    await _automation(
        svc,
        channel.id,
        conditions={
            "groups": [{"rules": [{"field": "item.project", "op": "is", "value": str(home.id)}]}],
            "expression": "'urgent' in item.title",
        },
    )
    await _done(svc, "urgent bill", project_id=home.id)
    await _done(svc, "calm bill", project_id=home.id)
    await _done(svc, "urgent report", project_id=work.id)
    await delivery.deliver_due(svc, svc.clock())
    assert [json.loads(r.content)["item"] for r in receiver.requests] == ["urgent bill"]


async def test_a_burst_folds_into_one_message(svc: AggregatorService, receiver: Receiver) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id, per_minute=2)
    for n in range(5):
        await _done(svc, f"Task {n}")
    await delivery.deliver_due(svc, svc.clock())
    texts = [json.loads(r.content)["text"] for r in receiver.requests]
    assert len(texts) == 3 and texts[-1].startswith("…and 3 more")


async def test_a_template_that_fails_is_a_failed_run_never_retried(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    # Fine on the sample a save renders (no "done"), a division by zero on a completed task.
    automation = await _automation(svc, channel.id, message="{{ 1 / (1 - (item.done | int)) }}")
    await _done(svc, "Breaks")
    await delivery.deliver_due(svc, svc.clock())
    (run,) = await automations.list_runs(svc, automation.id)
    assert run.status == "failed" and "template" in (run.failure or "")
    assert receiver.requests == []


async def test_a_refused_send_is_retried_a_minute_later(
    svc: AggregatorService, receiver: Receiver
) -> None:
    receiver.status = 500
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    await _done(svc, "Retry me")
    await delivery.deliver_due(svc, svc.clock())
    (run,) = await automations.list_runs(svc, automation.id)
    # A minute after the try that failed.
    tried = datetime.fromisoformat(str(run.at))
    assert run.status == "pending" and run.next_at == (tried + timedelta(minutes=1)).isoformat()


async def test_a_backtest_counts_and_renders_past_events_and_sends_nothing(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    for title in ("One", "Two", "Three"):
        await _done(svc, title)
    draft = await automations.checked_draft(
        svc, events=["item.completed"], conditions={}, message="Done: {{ item.title }}",
        channel_id=channel.id,
    )  # fmt: skip
    result = await automations.backtest(svc, draft, days=7)
    assert result.matched == 3 and sum(result.per_day.values()) == 3
    assert [s.message for s in result.samples] == ["Done: Three", "Done: Two", "Done: One"]
    assert TOKEN not in json.dumps([s.request for s in result.samples])
    assert receiver.requests == []


async def test_a_preview_uses_the_newest_matching_event(svc: AggregatorService) -> None:
    channel = await _channel(svc)
    await _done(svc, "Older")
    await _done(svc, "Newest")
    draft = await automations.checked_draft(
        svc, events=["item.completed"], conditions={}, message="{{ item.title }}",
        channel_id=channel.id,
    )  # fmt: skip
    rendered, real = await automations.preview(svc, draft)
    assert real and rendered.message == "Newest"
    assert rendered.request is not None and "{{ secrets.token }}" in rendered.request["url"]


async def test_an_unknown_filter_is_caught_when_saved(svc: AggregatorService) -> None:
    channel = await _channel(svc)
    with pytest.raises(ValidationError) as err:
        await _automation(svc, channel.id, message="{{ item.title | shout }}")
    assert err.value.field == "message"
