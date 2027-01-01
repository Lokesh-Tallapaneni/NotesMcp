"""Regression tests for the findings of the code and architecture reviews of Automations."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import httpx
import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import StaleWriteError, ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.security.scope import Actor, ScopeError, acting_as
from notesmcp.services import automation_channels as channels
from notesmcp.services import automation_delivery as delivery
from notesmcp.services import automations
from tests.aggregator.test_outbound_webhooks import URL, Receiver, _service

TOKEN = "s3cr3t-token-value"
AGENT = Actor(prefix="nmk_bot", label="bot", scope="admin", kind="agent")
READER = Actor(prefix="nmk_reader", label="reader", scope="read", kind="person")
PAD = "x" * 500  # a reply as long as the excerpt a send keeps: it may have been clipped
WRITER = Actor(prefix="nmk_writer", label="writer", scope="write", kind="person")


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
    fields: dict[str, Any] = {
        "channel_id": None,
        "name": "Hook",
        "preset": "generic",
        "url": URL + "?k={{ secrets.token }}",
        "body": '{"text": {{ message | tojson }}, "event": {{ event.name | tojson }}}',
        "secret_values_given": {"token": TOKEN},
        **kw,
    }
    view, _ = await channels.save_channel(svc, **fields)
    return view


async def _automation(svc: AggregatorService, channel_id: str, **kw: Any) -> Any:
    fields: dict[str, Any] = {
        "automation_id": None,
        "name": "Done",
        "events": ["item.completed"],
        "conditions": {},
        "message": "{{ item.title }}",
        "channel_id": channel_id,
        "enabled": True,
        **kw,
    }
    return await automations.save_automation(svc, **fields)


async def _done(svc: AggregatorService, title: str) -> str:
    item = await svc.add_item(title=title, is_task=True)
    await svc.mark_done(ItemId(item.id))
    return str(item.id)


def _texts(receiver: Receiver) -> list[str]:
    return [json.loads(r.content)["text"] for r in receiver.requests]


@pytest.mark.parametrize(
    "text",
    [
        "__NOTESMCP_SECRET_token__",  # the marker as it was before marks
        "__NOTESMCP_SECRET_0123456789abcdef_token__",  # a guessed mark
    ],
)
async def test_a_marker_in_an_items_text_is_never_filled_with_the_secret(
    svc: AggregatorService, receiver: Receiver, text: str
) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id, message="{{ item.body }}")
    item = await svc.add_item(title="Planted", body=text, is_task=True)
    await svc.mark_done(ItemId(item.id))
    assert await delivery.deliver_due(svc, svc.clock()) == 1
    (request,) = receiver.requests
    assert request.url.params["k"] == TOKEN  # the channel's own marker is filled
    assert TOKEN not in request.content.decode()
    assert json.loads(request.content)["text"] == text


async def test_a_condition_that_raises_turns_its_automation_off_and_spares_the_others(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    broken = await _automation(
        svc, channel.id, name="Broken", conditions={"expression": "1 / (item.done | int - 1)"}
    )
    await _automation(svc, channel.id, name="Fine")
    await _done(svc, "Pay rent")
    assert await delivery.deliver_due(svc, svc.clock()) == 1
    assert _texts(receiver) == ["Pay rent"]
    off = await automations.get_automation(svc, broken.id)
    assert not off.enabled
    assert off.disabled_reason and "ZeroDivisionError" in off.disabled_reason


async def test_a_burst_past_the_limit_folds_into_one_message_a_minute(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id, per_minute=1)
    for n in range(3):
        await _done(svc, f"Task {n}")
    await delivery.deliver_due(svc, svc.clock())
    # One write at a time after the limit: one fold waits and grows, not a message per write.
    for n in range(3, 6):
        await _done(svc, f"Task {n}")
        await delivery.deliver_due(svc, svc.clock())
    events = [json.loads(r.content)["event"] for r in receiver.requests]
    assert events == ["item.completed", "folded"]
    assert json.loads(receiver.requests[1].content)["text"].startswith("…and 2 more")
    waiting = [r for r in await automations.list_runs(svc, automation.id) if r.status == "pending"]
    assert [json.loads(r.request)["fold"]["count"] for r in waiting] == [3]


async def test_nothing_waits_for_a_channel_that_is_off(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id)
    await channels.set_channel_enabled(svc, channel.id, False)
    await _done(svc, "While off")
    await delivery.deliver_due(svc, svc.clock())
    await channels.set_channel_enabled(svc, channel.id, True)
    assert await delivery.deliver_due(svc, svc.clock()) == 0
    assert receiver.requests == []


async def test_an_automations_own_failures_never_turn_its_shared_channel_off(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id, message="{{ 1 / (1 - (item.done | int)) }}")
    for n in range(12):
        await _done(svc, f"Task {n}")
    await delivery.deliver_due(svc, svc.clock())
    (view,) = await channels.list_channels(svc)
    assert view.enabled and view.consecutive_failures == 0


async def test_a_run_waiting_for_a_retry_holds_back_its_automations_later_runs(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    receiver.status = 502
    await _done(svc, "First")
    await delivery.deliver_due(svc, svc.clock())
    receiver.status = 200
    await _done(svc, "Second")
    await delivery.deliver_due(svc, svc.clock())
    assert _texts(receiver) == ["First"]  # only the failed try; Second waits behind it
    statuses = [r.status for r in await automations.list_runs(svc, automation.id)]
    assert statuses == ["pending", "pending"]


async def test_a_folded_run_is_not_sent_as_a_test_event(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id, per_minute=1)
    for n in range(3):
        await _done(svc, f"Task {n}")
    await delivery.deliver_due(svc, svc.clock())
    assert [json.loads(r.content)["event"] for r in receiver.requests] == [
        "item.completed",
        "folded",
    ]


async def test_a_write_key_cannot_save_an_automation_that_is_on(svc: AggregatorService) -> None:
    channel = await _channel(svc)
    with acting_as(WRITER), pytest.raises(ScopeError):
        await _automation(svc, channel.id)
    with acting_as(WRITER):
        draft = await _automation(svc, channel.id, enabled=False)
    assert not draft.enabled


async def test_turning_on_what_changed_since_it_was_reviewed_is_refused(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    with acting_as(AGENT):
        draft = await _automation(svc, channel.id, enabled=False)
        await _automation(svc, channel.id, automation_id=draft.id, enabled=False,
                          message="{{ item.body }}")  # fmt: skip
    with pytest.raises(StaleWriteError):
        await automations.set_enabled(svc, draft.id, True, seen=draft.updated_at)
    assert not (await automations.get_automation(svc, draft.id)).enabled


async def test_an_agent_previews_the_message_but_never_the_channels_request(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc, url=URL + "/T0/B0/typed-in-token?k={{ secrets.token }}")
    await _done(svc, "Shown")
    draft = await automations.draft_of(svc, (await _automation(svc, channel.id, enabled=False)).id)
    with acting_as(AGENT):
        rendered, _ = await automations.preview(svc, draft)
    assert rendered.message == "Shown" and rendered.request is None
    rendered, _ = await automations.preview(svc, draft)
    assert rendered.request is not None and "mark" not in rendered.request
    assert rendered.request["url"].endswith("?k={{ secrets.token }}")


def _when(field: str, op: str, value: Any) -> dict[str, Any]:
    return {"groups": [{"rules": [{"field": field, "op": op, "value": value}]}]}


async def test_item_deleted_with_a_condition_it_can_never_meet_is_refused(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    project = await svc.create_project(name="Work")
    with pytest.raises(ValidationError) as err:
        await _automation(svc, channel.id, events=["item.deleted"],
                          conditions=_when("item.project", "is", str(project.id)))  # fmt: skip
    assert err.value.field == "conditions.groups[0].rules[0]"


@pytest.mark.parametrize("value", [["task"], {"a": 1}, 3])
async def test_a_condition_of_the_wrong_type_is_a_validation_error(
    svc: AggregatorService, value: Any
) -> None:
    channel = await _channel(svc)
    with pytest.raises(ValidationError) as err:
        await _automation(svc, channel.id, conditions=_when("item.kind", "is", value))
    assert err.value.field == "conditions.groups[0].rules[0].value"


async def test_each_comment_event_says_its_own_comment(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id, events=["comment.created"], message="{{ comment.body }}")
    item = await svc.add_item(title="Pay rent", is_task=True)
    await svc.add_comment(ItemId(item.id), "First comment")
    await svc.add_comment(ItemId(item.id), "Second comment")
    await delivery.deliver_due(svc, svc.clock())
    assert _texts(receiver) == ["First comment", "Second comment"]


async def test_comments_made_in_one_clock_tick_are_still_told_apart(
    svc: AggregatorService, receiver: Receiver, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = await _channel(svc)
    await _automation(svc, channel.id, events=["comment.created"], message="{{ comment.body }}")
    item = await svc.add_item(title="Pay rent", is_task=True)
    tick = svc.clock()
    monkeypatch.setattr(svc._writes, "_clock", lambda: tick)
    bodies = ["First comment", "Second comment", "Third comment"]
    for body in bodies:
        await svc.add_comment(ItemId(item.id), body)
    await delivery.deliver_due(svc, svc.clock())
    assert _texts(receiver) == bodies


@pytest.mark.parametrize("header", ["Transfer-Encoding", "Connection", "User-Agent"])
async def test_a_channel_cannot_set_a_header_that_changes_how_the_request_travels(
    svc: AggregatorService, header: str
) -> None:
    with pytest.raises(ValidationError) as err:
        await _channel(svc, headers={header: "x"})
    assert err.value.field == f"headers.{header}"


# CodeRabbit on #249 ----------------------------------------------------------------------------


async def test_a_public_channel_with_secrets_must_use_https() -> None:
    strict = await _service(webhooks_allow_private=False)
    try:
        with pytest.raises(ValidationError) as err:
            await _channel(strict, url="http://hooks.example.com/x?k={{ secrets.token }}")
        assert err.value.field == "url" and "https" in err.value.reason
    finally:
        await strict.cache.close()


async def test_editing_a_channel_keeps_what_the_edit_does_not_name(svc: AggregatorService) -> None:
    channel = await _channel(svc, method="PUT", content_type="text/plain", body="{{ message }}",
                             headers={"X-Kind": "note"})  # fmt: skip
    edited, _ = await channels.save_channel(svc, channel_id=channel.id, name="Renamed",
                                            preset="generic")  # fmt: skip
    assert (edited.method, edited.content_type, edited.body, edited.headers) == (
        "PUT",
        "text/plain",
        "{{ message }}",
        {"X-Kind": "note"},
    )
    assert edited.url == channel.url


async def test_a_run_queued_before_its_channel_moved_is_not_sent(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    await _done(svc, "Queued")
    await delivery.queue_runs(svc, await svc.cache.automations.get_automation(automation.id),
                              svc.clock())  # fmt: skip
    await channels.save_channel(svc, channel_id=channel.id, name="Hook", preset="generic",
                                url=URL + "/moved?k={{ secrets.token }}")  # fmt: skip
    await delivery.deliver_due(svc, svc.clock())
    assert receiver.requests == []
    (run,) = await automations.list_runs(svc, automation.id)
    assert run.status == "failed" and "changed after this was queued" in str(run.failure)


async def test_a_secret_the_receiver_echoes_is_never_stored(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    def echo(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=f"bad request to {request.url}")

    real = delivery.send_request

    async def send(*args: Any, **kwargs: Any) -> Any:
        return await real(*args, **kwargs, transport=httpx.MockTransport(echo))

    monkeypatch.setattr(delivery, "send_request", send)
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    await _done(svc, "Echo")
    await delivery.deliver_due(svc, svc.clock())
    (run,) = await automations.list_runs(svc, automation.id)
    assert "[secret]" in str(run.response_excerpt) and TOKEN not in str(run.response_excerpt)


async def test_a_due_run_is_not_sent_once_its_automation_is_off_or_past_the_deadline(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    await _done(svc, "Due")
    stored = await svc.cache.automations.get_automation(automation.id)
    await delivery.queue_runs(svc, stored, svc.clock())
    due = await svc.cache.automations.list_due_runs(svc.clock(), limit=10)
    assert await delivery._send_due(svc, due, deadline=0.0) == 0  # past its deadline
    await automations.set_enabled(svc, automation.id, False)
    assert await delivery._send_due(svc, due, deadline=float("inf")) == 0  # turned off
    assert receiver.requests == []
    assert [r.status for r in await automations.list_runs(svc, automation.id)] == ["pending"]


async def test_an_agents_save_never_lands_on_an_automation_turned_on_meanwhile(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    on = await _automation(svc, channel.id)
    stored = await svc.cache.automations.get_automation(on.id)
    assert stored is not None
    store = svc.cache.automations
    assert not await store.save_automation(replace(stored, enabled=False, message="x"),
                                           only_draft=True)  # fmt: skip
    assert not await store.delete_automation(on.id, only_draft=True)
    kept = await automations.get_automation(svc, on.id)
    assert kept.enabled and kept.message == "{{ item.title }}"


async def test_turning_on_needs_the_version_reviewed(svc: AggregatorService) -> None:
    channel = await _channel(svc)
    draft = await _automation(svc, channel.id, enabled=False)
    with pytest.raises(ValidationError) as err:
        await automations.set_enabled(svc, draft.id, True)
    assert err.value.field == "updated_at"


async def test_tls_is_checked_on_the_address_with_its_secrets_filled_in() -> None:
    strict = await _service(webhooks_allow_private=False)
    try:
        with pytest.raises(ValidationError) as err:
            given = {"webhook_url": "http://hooks.example.com/T0/B0/x"}
            await channels.save_channel(strict, channel_id=None, name="Chat", preset="slack",
                                        secret_values_given=given)  # fmt: skip
        assert err.value.field == "url" and "https" in err.value.reason
    finally:
        await strict.cache.close()


async def test_plain_http_to_a_public_address_is_refused_even_where_private_ones_are_allowed(
    svc: AggregatorService,
) -> None:
    with pytest.raises(ValidationError) as err:
        # example.com's public address: a literal, so no DNS lookup in the test.
        public = "http://93.184.216.34"  # personal-scan: allow
        await _channel(svc, url=public + "/hook?k={{ secrets.token }}")
    assert err.value.field == "url" and "https" in err.value.reason
    assert (await _channel(svc)).url.startswith("http://127.0.0.1")  # a local receiver is fine


async def test_editing_a_channel_without_naming_signing_keeps_it(svc: AggregatorService) -> None:
    channel = await _channel(svc, sign=True)
    edited, _ = await channels.save_channel(svc, channel_id=channel.id, name="Renamed",
                                            preset="generic")  # fmt: skip
    assert edited.sign


async def test_plain_http_to_a_name_with_any_public_address_is_refused(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def mixed(host: str, port: int) -> list[str]:
        return ["93.184.216.34", "127.0.0.1"]  # personal-scan: allow

    monkeypatch.setattr(channels, "resolve_addresses", mixed)
    with pytest.raises(ValidationError) as err:
        await _channel(svc, url="http://mixed.example/hook?k={{ secrets.token }}")
    assert err.value.field == "url" and "https" in err.value.reason


@pytest.mark.parametrize(
    ("reply", "shown"),
    [
        ("chat 4242 not found", "chat [secret] not found"),
        ("order 142420 ok", "order 142420 ok"),  # a short secret only as a whole word
        (PAD + "bad token s3cr3t-to", PAD + "bad token [secret]"),  # cut where it was clipped
        ("ends like s3cr3t-to", "ends like s3cr3t-to"),  # not clipped: left alone
    ],
)
def test_receiver_replies_hide_short_and_clipped_secrets(reply: str, shown: str) -> None:
    assert channels.scrubbed(reply, {"chat_id": "4242", "token": TOKEN}) == shown


async def test_a_stale_copy_of_a_run_already_handled_is_not_sent_again(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    await _done(svc, "Once")
    stored = await svc.cache.automations.get_automation(automation.id)
    assert stored is not None
    await delivery.queue_runs(svc, stored, svc.clock())
    stale = await svc.cache.automations.list_due_runs(svc.clock(), limit=10)
    assert await delivery.deliver_due(svc, svc.clock()) == 1
    assert await delivery._send_due(svc, stale, deadline=float("inf")) == 0
    assert len(receiver.requests) == 1


async def test_a_write_key_cannot_stop_or_remove_an_automation_that_is_on(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    live = await _automation(svc, channel.id)
    with acting_as(WRITER), pytest.raises(ScopeError):
        await _automation(svc, channel.id, automation_id=live.id, enabled=False)
    with acting_as(WRITER), pytest.raises(ScopeError):
        await automations.delete_automation(svc, live.id)
    assert (await automations.get_automation(svc, live.id)).enabled


async def test_a_private_only_send_refuses_an_address_that_became_public(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.aggregator import outbound_webhooks

    async def public(host: str, port: int, *, allow_private: bool = False) -> str:
        return "93.184.216.34"  # personal-scan: allow

    monkeypatch.setattr(outbound_webhooks, "resolve_public", public)
    result = await outbound_webhooks.send_request(
        "POST", "http://receiver.example/hook", {}, b"{}", allow_private=True, only_private=True
    )
    assert result.code is None and "https" in str(result.failure)


async def test_a_channel_address_cannot_be_built_from_item_fields(svc: AggregatorService) -> None:
    with pytest.raises(ValidationError) as err:
        await _channel(svc, url="https://{{ item.source_url }}?k={{ secrets.token }}")
    assert err.value.field == "url" and "item" in err.value.reason


@pytest.mark.parametrize(
    ("reply", "shown"),
    [
        ("echo token_abc123", "echo token_[secret]"),  # a short secret that is not a number
        (PAD + "cut at s3cr", PAD + "cut at [secret]"),  # a fragment of four at the cut
    ],
)
def test_short_secrets_inside_text_and_short_fragments_are_hidden(reply: str, shown: str) -> None:
    assert channels.scrubbed(reply, {"key": "abc123", "token": TOKEN}) == shown


async def test_a_read_keys_preview_shows_the_message_but_never_the_channels_request(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    await _done(svc, "Shown")
    draft = await automations.draft_of(svc, (await _automation(svc, channel.id, enabled=False)).id)
    with acting_as(READER):
        rendered, _ = await automations.preview(svc, draft)
    assert rendered.message == "Shown" and rendered.request is None


async def test_a_write_keys_save_never_lands_on_a_draft_turned_on_since_it_was_read(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = await _channel(svc)
    draft = await _automation(svc, channel.id, enabled=False)
    stale = await svc.cache.automations.get_automation(draft.id)
    await automations.set_enabled(svc, draft.id, True, seen=draft.updated_at)

    async def read_before_it_went_on(agg: Any, automation_id: str) -> Any:
        return stale

    monkeypatch.setattr(automations, "_automation", read_before_it_went_on)
    with acting_as(WRITER), pytest.raises(ValidationError):
        await _automation(svc, channel.id, automation_id=draft.id, enabled=False, name="Stopped")
    with acting_as(WRITER), pytest.raises(ValidationError):
        await automations.delete_automation(svc, draft.id)
    monkeypatch.undo()
    assert (await automations.get_automation(svc, draft.id)).enabled


async def test_send_test_never_pairs_a_new_secret_with_the_old_address(
    svc: AggregatorService, receiver: Receiver, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = await _channel(svc)
    real = channels.secret_values

    async def edited_meanwhile(agg: Any, stored: Any) -> dict[str, str]:
        values = await real(agg, stored)
        monkeypatch.setattr(channels, "secret_values", real)
        await channels.save_channel(svc, channel_id=channel.id, name="Hook", preset="generic",
                                    url=URL + "/new?k={{ secrets.token }}",
                                    secret_values_given={"token": "replacement-token"})  # fmt: skip
        return values

    monkeypatch.setattr(channels, "secret_values", edited_meanwhile)
    result = await channels.test_channel(svc, channel.id)
    assert receiver.requests == [] and "changed meanwhile" in str(result.failure)


async def test_a_read_key_sees_no_channel_details_in_a_preview_error(
    svc: AggregatorService,
) -> None:
    # Fine on the save's sample (not done), failing on a real completed task.
    channel = await _channel(svc, body="{{ (1 / (1 - (item.done | int))) | tojson }}")
    await _done(svc, "Done")
    draft = await automations.draft_of(svc, (await _automation(svc, channel.id, enabled=False)).id)
    with acting_as(READER):
        rendered, _ = await automations.preview(svc, draft)
    assert rendered.error == "the channel's request could not be built for this event"


async def test_a_write_key_cannot_erase_the_history_of_an_automation_that_ran(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    ran = await _automation(svc, channel.id)
    await _done(svc, "Sent once")
    await delivery.deliver_due(svc, svc.clock())
    await automations.set_enabled(svc, ran.id, False)
    with acting_as(WRITER), pytest.raises(ValidationError):
        await automations.delete_automation(svc, ran.id)
    assert len(await automations.list_runs(svc, ran.id)) == 1
    with acting_as(WRITER):
        never = await _automation(svc, channel.id, enabled=False, name="Never ran")
        await automations.delete_automation(svc, never.id)  # a draft that never ran is theirs


async def test_a_run_queued_before_a_secret_address_was_replaced_is_not_sent(
    svc: AggregatorService, receiver: Receiver
) -> None:
    old = {"webhook_url": URL + "/old"}
    channel, _ = await channels.save_channel(svc, channel_id=None, name="Chat", preset="slack",
                                             secret_values_given=old)  # fmt: skip
    automation = await _automation(svc, channel.id)
    await _done(svc, "Queued for the old receiver")
    stored = await svc.cache.automations.get_automation(automation.id)
    assert stored is not None
    await delivery.queue_runs(svc, stored, svc.clock())
    await channels.save_channel(svc, channel_id=channel.id, name="Chat", preset="slack",
                                secret_values_given={"webhook_url": URL + "/new"})  # fmt: skip
    await delivery.deliver_due(svc, svc.clock())
    assert receiver.requests == []


async def test_an_edit_started_from_an_older_channel_is_refused(svc: AggregatorService) -> None:
    channel = await _channel(svc)
    stored = await svc.cache.automations.get_channel(channel.id)
    assert stored is not None
    await channels.save_channel(svc, channel_id=channel.id, name="Hook", preset="generic",
                                secret_values_given={"token": "replacement-token"})  # fmt: skip
    # An edit that read the channel before that save lands on nothing.
    assert not await svc.cache.automations.save_channel(
        replace(stored, url=URL + "/old"), read=stored.generation, bump=True
    )


async def test_renaming_a_channel_keeps_the_messages_queued_for_it(
    svc: AggregatorService, receiver: Receiver
) -> None:
    channel = await _channel(svc)
    automation = await _automation(svc, channel.id)
    await _done(svc, "Still sent")
    stored = await svc.cache.automations.get_automation(automation.id)
    assert stored is not None
    await delivery.queue_runs(svc, stored, svc.clock())
    await channels.save_channel(svc, channel_id=channel.id, name="Renamed", preset="generic")
    assert await delivery.deliver_due(svc, svc.clock()) == 1


async def test_a_rule_that_was_live_stays_an_admins_to_remove_after_its_history_is_pruned(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    was_live = await _automation(svc, channel.id)
    await automations.set_enabled(svc, was_live.id, False)
    assert await automations.list_runs(svc, was_live.id) == []  # nothing left to protect
    with acting_as(WRITER), pytest.raises(ValidationError):
        await automations.delete_automation(svc, was_live.id)


async def test_a_pass_over_an_old_revision_neither_moves_nor_stops_the_edited_rule(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    live = await _automation(svc, channel.id)
    old = await svc.cache.automations.get_automation(live.id)
    assert old is not None
    await _automation(svc, channel.id, automation_id=live.id, message="{{ item.body }}")
    store = svc.cache.automations
    before = await store.get_automation(live.id)
    assert before is not None
    assert not await store.add_automation_runs(live.id, channel.id, read_from=old.cursor,
                                               read_to=old.cursor + 5, runs=[], at=svc.clock(),
                                               revision=old.updated_at)  # fmt: skip
    await store.mark_automation_failed(live.id, "old revision failed", at="x",
                                       revision=old.updated_at)  # fmt: skip
    after = await store.get_automation(live.id)
    assert after is not None and after.cursor == before.cursor and after.enabled


async def test_a_fold_never_grows_across_a_switch_to_another_channel(
    svc: AggregatorService,
) -> None:
    first = await _channel(svc)
    second = await _channel(svc, name="Second")
    automation = await _automation(svc, first.id, per_minute=1)
    for n in range(3):
        await _done(svc, f"Before {n}")
    stored = await svc.cache.automations.get_automation(automation.id)
    assert stored is not None
    await delivery.queue_runs(svc, stored, svc.clock())
    await _automation(svc, second.id, automation_id=automation.id, per_minute=1)
    await _done(svc, "After the switch")
    stored = await svc.cache.automations.get_automation(automation.id)
    assert stored is not None
    await delivery.queue_runs(svc, stored, svc.clock())
    folds = [r for r in await automations.list_runs(svc, automation.id) if r.event == "folded"]
    assert sorted((r.channel_id, json.loads(r.request)["fold"]["count"]) for r in folds) == sorted(
        [(first.id, 2), (second.id, 1)]
    )


async def test_an_edit_never_brings_back_a_channel_deleted_meanwhile(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    stored = await svc.cache.automations.get_channel(channel.id)
    assert stored is not None
    await channels.delete_channel(svc, channel.id)
    assert not await svc.cache.automations.save_channel(stored, read=stored.generation, bump=True)
    assert await svc.cache.automations.get_channel(channel.id) is None


async def test_resending_an_unchanged_secret_keeps_the_generation(svc: AggregatorService) -> None:
    channel = await _channel(svc)
    given = {"token": TOKEN}
    same, _ = await channels.save_channel(svc, channel_id=channel.id, name="Hook",
                                          preset="generic", secret_values_given=given)  # fmt: skip
    assert same.generation == channel.generation


async def test_an_edit_from_a_channel_loaded_before_another_edit_is_refused(
    svc: AggregatorService,
) -> None:
    channel = await _channel(svc)
    await channels.save_channel(svc, channel_id=channel.id, name="Hook", preset="generic",
                                url=URL + "/moved?k={{ secrets.token }}")  # fmt: skip
    with pytest.raises(StaleWriteError):
        await channels.save_channel(svc, channel_id=channel.id, name="Renamed", preset="generic",
                                    generation=channel.generation)  # fmt: skip
