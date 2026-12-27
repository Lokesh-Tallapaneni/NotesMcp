"""Automations and webhooks react to records: every event once, on typed joined conditions."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from notesmcp.aggregator import outbound_webhooks as sending
from notesmcp.aggregator.outbound_webhooks import deliver_due
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import StaleWriteError, ValidationError
from notesmcp.core.fence import Fence
from notesmcp.core.limits import MAX_RECORD_CHANGES
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import automation_channels as channels
from notesmcp.services import automation_delivery as delivery
from notesmcp.services import automations, record_types, records
from notesmcp.services import outbound_webhooks as webhooks
from notesmcp.services.record_bulk import bulk_records
from tests.aggregator.test_outbound_webhooks import URL, Receiver, _service

AGENT = Actor(prefix="nmk_bot", label="bot", scope="write", kind="agent")
RECORD_EVENTS = ["record.created", "record.updated", "record.archived", "record.restored",
                 "record.deleted"]  # fmt: skip


@pytest.fixture
async def svc() -> Any:
    service = await _service(public_url="https://notes.example")
    yield service
    await service.cache.close()


@pytest.fixture
def receiver(monkeypatch: pytest.MonkeyPatch) -> Receiver:
    got = Receiver()
    real = delivery.send_request

    async def send(*args: Any, **kwargs: Any) -> Any:
        return await real(*args, **kwargs, transport=httpx.MockTransport(got))

    monkeypatch.setattr(delivery, "send_request", send)
    return got


class Sales:
    """A Sales project with Company and Deal types."""

    def __init__(self, svc: AggregatorService, project: str, deal: str) -> None:
        self.svc, self.project, self.deal = svc, project, deal

    async def write(self, record_id: str | None = None, **values: Any) -> str:
        done = await records.write_record(self.svc, self.project, "Deal", values,
                                          record_id=record_id, author="t")  # fmt: skip
        return str(done.record["id"])

    def rule(self, field: str, op: str, value: Any = None) -> dict[str, Any]:
        rule = {"field": f"record.fields.{field}", "op": op, "record_type": self.deal}
        return rule if value is None else {**rule, "value": value}

    def when(self, field: str, op: str, value: Any = None) -> dict[str, Any]:
        return {"groups": [{"rules": [self.rule(field, op, value)]}]}


@pytest.fixture
async def sales(svc: AggregatorService) -> Sales:
    parent = await svc.create_project("Work")
    project = str((await svc.create_project("Sales", parent.id)).id)
    company = RecordTypeDef("Company", "", (FieldDef("name", FieldKind.TEXT),))
    await record_types.define_type(svc, project, company, author="t")
    deal = RecordTypeDef(
        "Deal",
        "",
        (
            FieldDef("name", FieldKind.TEXT),
            FieldDef("stage", FieldKind.ENUM, options=("New", "Won", "Lost")),
            FieldDef("amount", FieldKind.MONEY, currency="EUR"),
            FieldDef("company", FieldKind.REFERENCE, target_type="Company"),
        ),
    )
    made = await record_types.define_type(svc, project, deal, author="t")
    return Sales(svc, project, str(made["id"]))


async def _automation(svc: AggregatorService, **kw: Any) -> Any:
    channel, _ = await channels.save_channel(
        svc, channel_id=None, name="Hook", preset="generic", url=URL,
        body='{"text": {{ message | tojson }}}',
    )  # fmt: skip
    fields = {
        "automation_id": None,
        "name": "Deals",
        "conditions": {},
        "enabled": True,
        "message": "{{ event.name }} {{ record.title }}",
        "channel_id": channel.id,
        **kw,
    }
    return await automations.save_automation(svc, **fields)  # fmt: skip


async def _texts(svc: AggregatorService, receiver: Receiver) -> list[str]:
    await delivery.deliver_due(svc, svc.clock())
    sent = [json.loads(r.content)["text"] for r in receiver.requests]
    receiver.requests.clear()
    return sent


async def _hook(svc: AggregatorService, events: list[str], **kw: Any) -> Any:
    view, _ = await webhooks.create_webhook(svc, url=URL, events=events,
                                            **{"project_id": None, **kw})  # fmt: skip
    return view


async def _bodies(svc: AggregatorService) -> list[dict[str, Any]]:
    got = Receiver()
    await deliver_due(svc.cache, svc.credential_store, datetime.now(UTC), allow_private=True,
                      day=svc.local_day, transport=httpx.MockTransport(got))  # fmt: skip
    return got.bodies()


async def test_each_kind_of_record_change_is_one_event_sent_once(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    await _automation(svc, events=RECORD_EVENTS)
    await _hook(svc, RECORD_EVENTS)
    rid = await sales.write(name="Acme", stage="New")
    await sales.write(rid, stage="Won")
    await sales.write(rid, stage="Won")  # nothing changed: no event
    await records.archive_record(svc, rid, True)
    await records.archive_record(svc, rid, False)
    await records.delete_record(svc, rid)
    assert await _texts(svc, receiver) == [f"{e} Acme" for e in RECORD_EVENTS]
    assert await _texts(svc, receiver) == []
    assert [b["event"] for b in await _bodies(svc)] == RECORD_EVENTS
    assert await _bodies(svc) == []


async def test_bulk_and_upsert_writes_are_events_too(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    ids = [await sales.write(name=f"D{n}", stage="New") for n in range(3)]
    await _automation(svc, events=RECORD_EVENTS)
    await bulk_records(svc, sales.project, "Deal", "set_field", ids=ids, field="stage",
                       value="Won", author="t")  # fmt: skip
    await bulk_records(svc, sales.project, "Deal", "delete", ids=ids[:2], author="t")
    assert await _texts(svc, receiver) == [
        "record.updated D0", "record.updated D1", "record.updated D2",
        "record.deleted D0", "record.deleted D1",
    ]  # fmt: skip


async def test_when_status_becomes_won_reads_the_change_even_after_a_busy_minute_or_a_delete(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    message = "{{ record.title }}: {{ change.before.stage }} to {{ change.after.stage }}"
    await _automation(svc, events=["record.updated"], message=message, per_minute=120,
                      conditions=sales.when("stage", "changed_to", "Won"))  # fmt: skip
    busy = await sales.write(name="Busy", stage="New")
    await sales.write(busy, stage="Won")
    for n in range(MAX_RECORD_CHANGES + 5):
        await sales.write(busy, name=f"Busy {n}")
    gone = await sales.write(name="Gone", stage="Lost")
    await sales.write(gone, stage="Won")
    await records.delete_record(svc, gone)
    assert await _texts(svc, receiver) == [f"Busy {MAX_RECORD_CHANGES + 4}: New to Won",
                                           "Gone: Lost to Won"]  # fmt: skip


async def test_a_message_reads_a_record_as_a_person_does(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    company = await records.write_record(svc, sales.project, "Company", {"name": "Acme"},
                                         author="t")  # fmt: skip
    await _automation(
        svc,
        events=["record.created"],
        message="{{ who.name }} · {{ record.type }} · {{ record.project }} · {{ record.fields."
        "amount }} · {{ record.fields.company }} · [{{ record.fields.stage }}] {{ record.url }}",
    )
    with acting_as(AGENT):
        rid = await sales.write(name="D", company=str(company.record["id"]),
                                amount={"amount": "1200.00", "currency": "EUR"})  # fmt: skip
    # The Company was added first: only the deal comes after the automation was turned on.
    assert await _texts(svc, receiver) == [
        f"bot · Deal · Work › Sales · 1200.00 EUR · Acme · [] https://notes.example/record/{rid}"  # noqa: RUF001
    ]


async def test_a_webhook_filters_records_by_rules_and_project_and_sends_the_record(
    svc: AggregatorService, sales: Sales
) -> None:
    work = next(p for p in await svc.cache.list_project_rows() if p["name"] == "Work")
    other = await svc.create_project("Other")
    rules = {
        "match": "any",
        "groups": [
            {"rules": [sales.rule("stage", "is", "Won"), sales.rule("amount", "gt", 900)]},
            {"rules": [{"field": "who.kind", "op": "is", "value": "agent"}]},
        ],
    }
    hook = await _hook(svc, ["record.created", "record.updated"], project_id=str(work["id"]),
                       conditions=rules)  # fmt: skip
    await _hook(svc, ["record.created"], project_id=str(other.id))
    big = await sales.write(name="Big", stage="Won",
                            amount={"amount": "1200", "currency": "EUR"})  # fmt: skip
    await sales.write(name="Small", stage="Won", amount={"amount": "95", "currency": "EUR"})
    await sales.write(big, name="Bigger")
    created, updated = await _bodies(svc)
    assert created["record"] == {
        "id": big, "type": "Deal", "type_id": sales.deal, "title": "Bigger",
        "project_id": sales.project, "archived": False,
        "fields": {"name": "Bigger", "stage": "Won", "company": None,
                   "amount": {"amount": "1200", "currency": "EUR"}},
    }  # fmt: skip
    assert "changes" not in created and "item" not in created
    assert updated["changes"] == {"name": ["Big", "Bigger"]} and updated["record_id"] == big
    # Conditions stay through an edit that does not name them, and {} drops them.
    assert (await webhooks.update_webhook(svc, hook.id, enabled=False)).conditions["groups"]
    assert (await webhooks.update_webhook(svc, hook.id, conditions={})).conditions == {}


async def test_a_webhook_turned_back_on_resumes_with_the_records_deleted_meanwhile(
    svc: AggregatorService, sales: Sales
) -> None:
    hook = await _hook(svc, ["record.updated", "record.deleted"])
    rid = await sales.write(name="Acme", stage="New")
    await webhooks.update_webhook(svc, hook.id, enabled=False)
    await sales.write(rid, stage="Won")
    await records.delete_record(svc, rid)
    await svc.cache.records.prune_record_events()
    await webhooks.update_webhook(svc, hook.id, enabled=True)
    bodies = await _bodies(svc)
    assert [b["event"] for b in bodies] == ["record.updated", "record.deleted"]
    assert all(b["record"]["fields"]["stage"] == "Won" for b in bodies)


async def test_item_and_record_events_mix_in_the_order_they_happened(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    rules = {
        "match": "any",
        "groups": [
            {"rules": [{"field": "item.priority", "op": "is", "value": "high"}]},
            {"rules": [sales.rule("stage", "is", "Won")]},
        ],
    }
    await _automation(svc, events=["item.created", "record.created"], conditions=rules,
                      message="{{ item.title or record.title }}")  # fmt: skip
    await sales.write(name="First", stage="Won")
    await svc.set_priority((await svc.add_item(title="Second")).id, "high")
    await sales.write(name="Third", stage="Won")
    await sales.write(name="Lost", stage="Lost")
    await svc.add_item(title="Calm")
    assert await _texts(svc, receiver) == ["First", "Second", "Third"]


async def test_a_message_is_tried_for_each_kind_of_event_when_saved(
    svc: AggregatorService, sales: Sales
) -> None:
    with pytest.raises(ValidationError) as err:
        await _automation(svc, events=["item.created", "record.created"],
                          message="{{ record.fields.name + 1 }}")  # fmt: skip
    assert err.value.field == "message" and "an event about" in err.value.reason
    # A number of the type the message is about renders in the sample.
    saved = await _automation(svc, events=["record.created"],
                              message="{{ record.fields.stage | upper }}")  # fmt: skip
    assert saved.enabled


@pytest.mark.parametrize(
    ("field", "value", "says"),
    [("record.type", "gone", "no record type gone"), ("record.project", "gone", "no project gone")],
)
async def test_a_rule_names_things_that_exist(
    svc: AggregatorService, sales: Sales, field: str, value: str, says: str
) -> None:
    rules = {"groups": [{"rules": [{"field": field, "op": "is", "value": value}]}]}
    with pytest.raises(ValidationError) as err:
        await _hook(svc, ["record.created"], conditions=rules)
    assert err.value.field == "conditions.groups[0].rules[0].value" and says in err.value.reason
    with pytest.raises(ValidationError) as err:
        await _hook(svc, ["record.created"], conditions=sales.when("company", "is", "gone"))
    assert "no record gone" in err.value.reason


async def test_new_events_must_be_able_to_meet_the_rules_a_webhook_keeps(
    svc: AggregatorService, sales: Sales
) -> None:
    hook = await _hook(svc, ["record.created"], conditions=sales.when("stage", "is", "Won"))
    with pytest.raises(ValidationError) as err:
        await webhooks.update_webhook(svc, hook.id, events=["item.created"])
    assert "it is about a record" in err.value.reason


async def test_preview_and_backtest_read_the_record_log(
    svc: AggregatorService, sales: Sales
) -> None:
    channel, _ = await channels.save_channel(svc, channel_id=None, name="H", preset="generic",
                                             url=URL)  # fmt: skip
    draft = await automations.checked_draft(
        svc, events=["record.updated"], message="{{ record.title }} {{ record.fields.stage }}",
        conditions=sales.when("stage", "changed_to", "Won"), channel_id=channel.id,
    )  # fmt: skip
    shown, real = await automations.preview(svc, draft)
    assert not real and shown.message == "A test from NotesMCP New"
    for n in range(3):
        rid = await sales.write(name=f"D{n}", stage="New")
        await sales.write(rid, stage="Won" if n else "Lost")
    shown, real = await automations.preview(svc, draft)
    assert real and shown.message == "D2 Won" and shown.record_id == rid
    tried = await automations.backtest(svc, draft, days=7)
    assert (tried.matched, tried.changes_read) == (2, 6)
    assert [s.message for s in tried.samples] == ["D2 Won", "D1 Won"]


async def test_a_fenced_caller_learns_nothing_of_types_and_records_outside(
    svc: AggregatorService, sales: Sales
) -> None:
    channel, _ = await channels.save_channel(svc, channel_id=None, name="H", preset="generic",
                                             url=URL)  # fmt: skip
    await sales.write(name="Hidden", stage="Won")
    home = str((await svc.create_project("Home")).id)
    fence = Fence(roots=((home, "write"),), read=frozenset({home}), write=frozenset({home}))
    with acting_as(Actor(prefix="nmk_f", label="f", scope="write", kind="agent", fence=fence)):
        assert (await automations.catalog(svc)).record_types == []
        with pytest.raises(ValidationError) as err:
            await automations.checked_draft(
                svc, events=["record.updated"], message="x", channel_id=channel.id,
                conditions=sales.when("nope", "is", "x"),
            )  # fmt: skip
        assert "stage" not in err.value.reason, "the type's fields are not named"
        draft = await automations.checked_draft(
            svc, events=["record.created"], message="{{ record.title }}", conditions={},
            channel_id=channel.id,
        )  # fmt: skip
        assert (await automations.backtest(svc, draft, days=7)).matched == 0
        assert (await automations.preview(svc, draft))[1] is False


async def test_the_catalog_lists_each_types_fields_with_their_kinds(
    svc: AggregatorService, sales: Sales
) -> None:
    found = await automations.catalog(svc)
    deal = next(t for t in found.record_types if t["id"] == sales.deal)
    assert deal["project"] == "Work › Sales"  # noqa: RUF001
    assert deal["fields"][1:] == [
        {"name": "stage", "kind": "enum", "options": ["New", "Won", "Lost"]},
        {"name": "amount", "kind": "money", "currency": "EUR"},
        {"name": "company", "kind": "reference", "target_type": "Company"},
    ]
    assert "changed_to" in found.operators["enum"]
    assert {t["name"] for t in found.triggers} >= set(RECORD_EVENTS)


async def test_record_values_are_not_logged(
    svc: AggregatorService, receiver: Receiver, sales: Sales, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    receiver.status = 500
    await _automation(svc, events=["record.created"])
    await _hook(svc, ["record.created"])
    await sales.write(name="Very private deal")
    await _texts(svc, receiver)
    await _bodies(svc)
    ours = [r for r in caplog.records if r.name.startswith("notesmcp")]
    assert "Very private deal" not in " ".join(str(r.__dict__) for r in ours)


async def test_a_new_assignee_is_still_an_item_update_to_a_webhook(svc: AggregatorService) -> None:
    item = await svc.add_item(title="Pay rent", is_task=True)
    await _hook(svc, ["item.updated"])
    await svc.set_assignee(item.id, "Sam")
    (body,) = await _bodies(svc)
    assert body["event"] == "item.updated" and body["item_id"] == str(item.id)


async def test_one_webhook_that_cannot_be_read_stops_no_other_and_loses_nothing(
    svc: AggregatorService, sales: Sales, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = await _hook(svc, ["record.created"], conditions=sales.when("stage", "is", "Won"))
    await _hook(svc, ["record.created"])
    await sales.write(name="Acme", stage="Won")
    real = sending.matching_contexts

    async def failing(cache: Any, conditions: Any, contexts: Any, **kw: Any) -> Any:
        if conditions:
            raise RuntimeError("broken")
        return await real(cache, conditions, contexts, **kw)

    with monkeypatch.context() as broken:
        broken.setattr(sending, "matching_contexts", failing)
        assert len(await _bodies(svc)) == 1
        assert await _bodies(svc) == []
    (late,) = await _bodies(svc)
    assert late["record"]["title"] == "Acme"
    assert len(await svc.cache.list_webhook_attempts(bad.id, limit=9)) == 1


async def test_an_edit_during_a_pass_is_read_again_under_the_new_rules(
    svc: AggregatorService, sales: Sales
) -> None:
    hook = await _hook(svc, ["record.created"])
    await sales.write(name="Lost", stage="Lost")
    old = await svc.cache.get_webhook(hook.id)
    assert old is not None
    await webhooks.update_webhook(svc, hook.id, conditions=sales.when("stage", "is", "Won"))
    assert await sending.queue_events(svc.cache, old, svc.clock(), day=svc.local_day) == 0
    await sales.write(name="Won", stage="Won")
    assert [b["record"]["title"] for b in await _bodies(svc)] == ["Won"]


async def test_an_items_payload_is_the_item_the_filter_saw(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = [(await svc.create_project(n)).id for n in ("A", "B")]
    await _hook(svc, ["item.created"], project_id=str(second))
    item = await svc.add_item(title="Moves", is_task=True, project_id=second)
    real, moved = svc.cache.get_item_rows_by_ids, []

    async def then_moved(ids: Any) -> Any:
        rows = await real(ids)
        if not moved:
            moved.append(1)
            await svc.update_item(item.id, project_id=first)
        return rows

    monkeypatch.setattr(svc.cache, "get_item_rows_by_ids", then_moved)
    (body,) = await _bodies(svc)
    assert body["project_id"] == body["item"]["project_id"] == str(second)


@pytest.mark.parametrize("record_first", [False, True])
async def test_events_keep_their_order_when_one_log_is_pages_behind(
    svc: AggregatorService,
    receiver: Receiver,
    sales: Sales,
    monkeypatch: pytest.MonkeyPatch,
    record_first: bool,
) -> None:
    for module in (sending, delivery):
        monkeypatch.setattr(module, "CHANGES_PER_READ", 2)
    events = ["item.created", "record.created"]
    await _hook(svc, events)
    await _automation(svc, events=events, message="{{ item.title or record.title }}")
    names = [f"{'R' if (n == 5) != record_first else 'I'}{n}" for n in range(6)]
    for name in names:
        if name.startswith("R"):
            await sales.write(name=name)
        else:
            await svc.add_item(title=name)
    bodies = await _bodies(svc)
    assert [(b.get("item") or b["record"])["title"] for b in bodies] == names
    assert await _texts(svc, receiver) == names


async def test_an_event_behind_pages_nobody_asked_for_is_not_a_minute_late(
    svc: AggregatorService, receiver: Receiver, sales: Sales, monkeypatch: pytest.MonkeyPatch
) -> None:
    for module in (sending, delivery):
        monkeypatch.setattr(module, "CHANGES_PER_READ", 2)
    await _hook(svc, ["record.created"])
    await _automation(svc, events=["record.created"])
    for n in range(7):
        await svc.add_item(title=f"I{n}")
    await sales.write(name="Acme")
    assert len(await _bodies(svc)) == 1
    assert await _texts(svc, receiver) == ["record.created Acme"]


async def test_money_inside_a_group_of_fields_reads_as_text_in_a_message(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    order = RecordTypeDef(
        "Order", "",
        (FieldDef("name", FieldKind.TEXT),
         FieldDef("total", FieldKind.OBJECT, fields=(FieldDef("due", FieldKind.MONEY),))),
    )  # fmt: skip
    made = await record_types.define_type(svc, sales.project, order, author="t")
    rule = {"field": "record.type", "op": "is", "value": str(made["id"])}
    await _automation(svc, events=["record.created", "record.updated"],
                      conditions={"groups": [{"rules": [rule]}]},
                      message="{{ record.fields.total.due + ' due' }} "
                      "{{ change.after }}")  # fmt: skip
    total = {"due": {"amount": "5.00", "currency": "EUR"}}
    done = await records.write_record(svc, sales.project, "Order", {"name": "A", "total": total},
                                      author="t")  # fmt: skip
    total = {"due": {"amount": "7.00", "currency": "EUR"}}
    await records.write_record(svc, sales.project, "Order", {"total": total}, author="t",
                               record_id=str(done.record["id"]))  # fmt: skip
    assert await _texts(svc, receiver) == [
        "7.00 EUR due {}",
        "7.00 EUR due {'total': {'due': '7.00 EUR'}}",
    ]


async def test_the_sample_is_of_the_type_the_rules_keep(
    svc: AggregatorService, sales: Sales
) -> None:
    ids = {}
    for name, kind in (("Aaa", FieldKind.TEXT), ("Bbb", FieldKind.NUMBER)):
        made = RecordTypeDef(name, "", (FieldDef("size", kind),))
        ids[name] = str(
            (await record_types.define_type(svc, sales.project, made, author="t"))["id"]
        )
    fields: dict[str, Any] = {"events": ["record.created"],
                              "message": "{{ record.fields.size + 1 }}"}  # fmt: skip

    def of(op: str, name: str) -> dict[str, Any]:
        return {"groups": [{"rules": [{"field": "record.type", "op": op, "value": ids[name]}]}]}

    assert (await _automation(svc, conditions=of("is", "Bbb"), **fields)).enabled
    with pytest.raises(ValidationError):
        await _automation(svc, conditions=of("is", "Aaa"), **fields)


async def test_deleting_a_record_does_not_make_room_for_more_messages_a_minute(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    await _automation(svc, events=["record.created", "record.deleted"], per_minute=1)
    rid = await sales.write(name="Acme")
    assert await _texts(svc, receiver) == ["record.created Acme"]
    await records.delete_record(svc, rid)
    (text,) = await _texts(svc, receiver)
    assert text.startswith("…and 1 more")


async def test_a_partial_edit_never_undoes_a_save_made_meanwhile(
    svc: AggregatorService, sales: Sales, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = await _hook(svc, ["record.created"])
    real, narrow = webhooks._checked_url, sales.when("stage", "is", "Won")

    async def slow(agg: AggregatorService, url: str) -> str:
        monkeypatch.setattr(webhooks, "_checked_url", real)
        await webhooks.update_webhook(svc, hook.id, conditions=narrow)
        return await real(agg, url)

    monkeypatch.setattr(webhooks, "_checked_url", slow)
    with pytest.raises(StaleWriteError) as err:
        await webhooks.update_webhook(svc, hook.id, url=URL + "/new")
    assert err.value.kind == "webhook"
    now = await svc.cache.get_webhook(hook.id)
    assert now is not None and now.url == URL and now.conditions["groups"]


async def test_an_edit_does_not_turn_on_a_webhook_that_failed_off_meanwhile(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = await _hook(svc, ["item.created"])
    for n in range(10):
        await svc.add_item(title=f"I{n}")
    real = webhooks._checked_url

    async def slow(agg: AggregatorService, url: str) -> str:
        down = httpx.MockTransport(lambda _: httpx.Response(500))
        await deliver_due(svc.cache, svc.credential_store, datetime.now(UTC), allow_private=True,
                          day=svc.local_day, transport=down)  # fmt: skip
        return await real(agg, url)

    monkeypatch.setattr(webhooks, "_checked_url", slow)
    view = await webhooks.update_webhook(svc, hook.id, url=URL + "/new")
    assert view.host and not view.enabled and view.disabled_reason


async def test_a_deleted_records_values_leave_the_webhook_call_log(
    svc: AggregatorService, sales: Sales
) -> None:
    hook = await _hook(svc, ["record.created"])
    other = await sales.write(name="Kept")
    sent = await sales.write(name="Private one")
    assert len(await _bodies(svc)) == 2
    waiting = await sales.write(name="Private two")
    now = datetime.now(UTC)

    async def fail(at: datetime) -> None:
        down = httpx.MockTransport(lambda _: httpx.Response(500, text="echo Private two"))
        await deliver_due(svc.cache, svc.credential_store, at, allow_private=True,
                          day=svc.local_day, transport=down)  # fmt: skip

    await fail(now)
    for rid in (sent, waiting):
        await records.delete_record(svc, rid)
    texts = {r.id: (r.status, r.payload) for r in await webhooks.list_attempts(svc, hook.id)}
    assert ("sent", "{}") in texts.values()
    pending = [p for status, p in texts.values() if status == "pending"]
    assert len(pending) == 1 and "Private two" in pending[0], "still needed to send it"
    # It gives up after its last retry: nothing of either record is left, the other's stays.
    for n in range(1, 6):
        await fail(now + timedelta(hours=n))
    rows = await webhooks.list_attempts(svc, hook.id)
    assert {r.status for r in rows} == {"sent", "failed"}
    assert not [r for r in rows if "Private" in r.payload + (r.response_excerpt or "")]
    assert [r for r in rows if other in r.payload] and all(r.at and r.response_code for r in rows)


def _without_stage() -> RecordTypeDef:
    company = FieldDef("company", FieldKind.REFERENCE, target_type="Company")
    amount = FieldDef("amount", FieldKind.MONEY, currency="EUR")
    return RecordTypeDef("Deal", "", (FieldDef("name", FieldKind.TEXT), amount, company))


@pytest.mark.parametrize("removed", ["keep", "delete"])
async def test_a_removed_fields_values_reach_no_message_and_deleting_them_empties_the_log(
    svc: AggregatorService, receiver: Receiver, sales: Sales, removed: Any
) -> None:
    await _hook(svc, ["record.updated", "record.deleted"])
    await _automation(svc, events=["record.updated"], message="{{ change.after }} {{ record }}")
    rid = await sales.write(name="Acme", stage="New")
    gone = await sales.write(name="Gone", stage="Lost")
    await sales.write(rid, stage="Won", name="Acme 2")
    await records.delete_record(svc, gone)
    await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                 confirm_breaking=True, removed_values=removed)  # fmt: skip
    rows = await svc.cache.records.list_record_events_after(0, limit=50)
    assert ("Won" in str(rows)) is (removed == "keep")
    assert ("Lost" in str(rows)) is (removed == "keep")
    updated, deleted = await _bodies(svc)
    assert updated["changes"] == {"name": ["Acme", "Acme 2"]}
    (text,) = await _texts(svc, receiver)
    for shown in (str(updated), str(deleted), text):
        assert "stage" not in shown and "Won" not in shown and "Lost" not in shown


async def test_values_logged_under_a_fields_old_name_go_when_the_renamed_field_is_deleted(
    svc: AggregatorService, sales: Sales
) -> None:
    await _hook(svc, ["record.updated"])
    rid = await sales.write(name="Acme", stage="New")
    await sales.write(rid, stage="Won")
    before = RecordTypeDef.from_json(
        (await svc.cache.records.get_record_type(sales.deal))["schema"]
    )
    renamed = replace(before, fields=tuple(
        replace(f, name="phase") if f.name == "stage" else f for f in before.fields))  # fmt: skip
    await record_types.edit_type(svc, sales.deal, renamed, author="t", confirm_breaking=True,
                                 renames={"stage": "phase"})  # fmt: skip
    rows = str(await svc.cache.records.list_record_events_after(0, limit=50))
    assert "Won" in rows and "phase" in rows and "stage" not in rows
    await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    assert "Won" not in str(await svc.cache.records.list_record_events_after(0, limit=50))


async def test_deleting_a_fields_values_empties_the_finished_calls_and_drops_the_waiting_ones(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    hook = await _hook(svc, ["record.created"])
    await _automation(svc, events=["record.created"], message="{{ record.fields.stage }}")
    await sales.write(name="Sent", stage="Lost")
    assert len(await _bodies(svc)) == 1 and await _texts(svc, receiver) == ["Lost"]
    await sales.write(name="Waiting", stage="Lost")
    now = datetime.now(UTC)
    down = httpx.MockTransport(lambda _: httpx.Response(500, text="echo Lost"))

    async def calls(at: datetime) -> dict[str, str]:
        await deliver_due(svc.cache, svc.credential_store, at, allow_private=True,
                          day=svc.local_day, transport=down)  # fmt: skip
        rows = await webhooks.list_attempts(svc, hook.id)
        return {r.status: r.payload + (r.response_excerpt or "") for r in rows}

    async def runs() -> list[str]:
        async with svc.cache._db.query("SELECT request FROM automation_runs ORDER BY id") as cur:
            return [str(r["request"]) async for r in cur]

    assert all("Lost" in text for text in (await calls(now)).values())
    (saved,) = await svc.cache.automations.list_automations()
    assert await delivery.queue_runs(svc, saved, now) == 1
    assert ["Lost" in run for run in await runs()] == [True, True]
    await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    left = await calls(now)
    assert left["sent"] == "{}" and await runs() == ["{}", "{}"]
    assert set(left) == {"sent", "failed"} and "Lost" not in str(left)
    assert "values were deleted" in left["failed"]
    assert await _bodies(svc) == [] and await _texts(svc, receiver) == []


async def test_an_answer_that_arrives_after_the_values_were_deleted_is_not_kept(
    svc: AggregatorService, sales: Sales
) -> None:
    hook = await _hook(svc, ["record.created"])
    await sales.write(name="Acme", stage="Lost")
    now = datetime.now(UTC)
    assert await sending.queue_events(svc.cache, await svc.cache.get_webhook(hook.id), now,
                                      day=svc.local_day) == 1  # fmt: skip
    (sent,) = await svc.cache.list_webhook_attempts(hook.id, limit=9)
    await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    await svc.cache.record_webhook_attempt(sent, code=500, excerpt="echo Lost", duration_ms=1,
                                           at=now, retry_at=now, failure="HTTP 500")  # fmt: skip
    (kept,) = await svc.cache.list_webhook_attempts(hook.id, limit=9)
    assert kept.status == "failed" and "Lost" not in str(kept)


async def _erase_stage(svc: AggregatorService, sales: Sales) -> None:
    await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip


@pytest.mark.parametrize("change", ["erased", "moved and narrowed", "off", "moved"])
async def test_an_edit_while_a_call_is_prepared_stops_it_before_it_connects(
    svc: AggregatorService, sales: Sales, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    hook = await _hook(svc, ["record.created", "record.updated"])
    await sales.write(name="Acme", stage="Lost")
    resolve, looked_up = sending.resolve_public, []

    async def slow_lookup(*args: Any, **kwargs: Any) -> Any:
        if not looked_up and change == "erased":
            await _erase_stage(svc, sales)
        elif not looked_up:
            given: dict[str, Any] = {
                "moved and narrowed": {"url": URL + "/new", "events": ["record.updated"]},
                "off": {"enabled": False},
                "moved": {"url": URL + "/new"},
            }[change]
            await webhooks.update_webhook(svc, hook.id, **given)
        looked_up.append(args)
        return await resolve(*args, **kwargs)

    monkeypatch.setattr(sending, "resolve_public", slow_lookup)
    got = Receiver()
    await deliver_due(svc.cache, svc.credential_store, datetime.now(UTC), allow_private=True,
                      day=svc.local_day, transport=httpx.MockTransport(got))  # fmt: skip
    assert [str(r.url).endswith("/new") for r in got.requests] == [True] * (change == "moved")
    (call,) = await svc.cache.list_webhook_attempts(hook.id, limit=9)
    after = {"off": ("pending", 0), "moved": ("sent", 1)}.get(change, ("failed", 1))
    assert (call.status, call.attempt) == after


@pytest.mark.parametrize("change", ["erased", "off"])
async def test_an_edit_while_a_run_is_prepared_stops_it_before_it_connects(
    svc: AggregatorService, receiver: Receiver, sales: Sales, monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:  # fmt: skip
    saved = await _automation(svc, events=["record.created"], message="{{ record.fields.stage }}")
    await sales.write(name="Acme", stage="Lost")
    resolve = sending.resolve_public

    async def slow_lookup(*args: Any, **kwargs: Any) -> Any:
        if change == "erased":
            await _erase_stage(svc, sales)
        else:
            await svc.cache.automations.mark_automation_failed(
                saved.id, "off", at=saved.updated_at, revision=saved.updated_at
            )
        return await resolve(*args, **kwargs)

    monkeypatch.setattr(sending, "resolve_public", slow_lookup)
    assert await _texts(svc, receiver) == []
    (run,) = await svc.cache.automations.list_runs(saved.id, limit=9)
    assert run.status == ("failed" if change == "erased" else "pending")


async def test_choosing_delete_on_an_edit_that_removes_no_field_drops_nothing(
    svc: AggregatorService, receiver: Receiver, sales: Sales
) -> None:
    hook = await _hook(svc, ["record.created"])
    await _automation(svc, events=["record.created"], message="{{ record.fields.stage }}")
    await sales.write(name="Acme", stage="Lost")
    now = datetime.now(UTC)
    stored = await svc.cache.get_webhook(hook.id)
    assert await sending.queue_events(svc.cache, stored, now, day=svc.local_day) == 1
    (automation,) = await svc.cache.automations.list_automations()
    assert await delivery.queue_runs(svc, automation, now) == 1
    row = await svc.cache.records.get_record_type(sales.deal)
    same = replace(RecordTypeDef.from_json(row["schema"]), purpose="What we sell")
    await record_types.edit_type(svc, sales.deal, same, author="t", removed_values="delete")
    assert len(await _bodies(svc)) == 1 and await _texts(svc, receiver) == ["Lost"]


@pytest.mark.parametrize("queued", ["before the delete", "after the delete"])
async def test_deleting_a_fields_values_also_drops_calls_about_deleted_records(
    svc: AggregatorService, receiver: Receiver, sales: Sales, queued: str
) -> None:
    hook = await _hook(svc, ["record.created"])
    saved = await _automation(svc, events=["record.created"], message="{{ record.fields.stage }}")
    rid = await sales.write(name="Acme", stage="Lost")
    now = datetime.now(UTC)

    async def queue() -> None:
        stored = await svc.cache.get_webhook(hook.id)
        assert await sending.queue_events(svc.cache, stored, now, day=svc.local_day) == 1
        (automation,) = await svc.cache.automations.list_automations()
        assert await delivery.queue_runs(svc, automation, now) == 1

    if queued == "before the delete":
        await queue()
    await records.delete_record(svc, rid)
    if queued == "after the delete":
        await queue()
    await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    assert await _bodies(svc) == [] and await _texts(svc, receiver) == []
    (call,) = await svc.cache.list_webhook_attempts(hook.id, limit=9)
    (run,) = await svc.cache.automations.list_runs(saved.id, limit=9)
    assert (call.status, call.payload, run.status, run.request) == ("failed", "{}", "failed", "{}")


@pytest.mark.parametrize("change", ["erased", "narrowed", "moved", "off"])
async def test_an_edit_while_a_batch_is_being_sent_counts_for_the_calls_after_it(
    svc: AggregatorService, sales: Sales, change: str
) -> None:
    hook = await _hook(svc, ["record.created", "record.updated"])
    await sales.write(name="First", stage="Lost")
    await sales.write(name="Second", stage="Lost")
    got: list[tuple[str, str]] = []

    async def receive(request: httpx.Request) -> httpx.Response:
        got.append((request.url.path, json.loads(request.content)["record"]["title"]))
        if len(got) == 1 and change == "erased":
            await record_types.edit_type(
                svc,
                sales.deal,
                _without_stage(),
                author="t",
                confirm_breaking=True,
                removed_values="delete",
            )
        elif len(got) == 1:
            given: dict[str, Any] = {
                "narrowed": {"events": ["record.updated"]},
                "moved": {"url": URL + "/moved"},
                "off": {"enabled": False},
            }[change]
            await webhooks.update_webhook(svc, hook.id, **given)
        return httpx.Response(200)

    await deliver_due(svc.cache, svc.credential_store, datetime.now(UTC), allow_private=True,
                      day=svc.local_day, transport=httpx.MockTransport(receive))  # fmt: skip
    first = (httpx.URL(URL).path, "First")
    moved = [(httpx.URL(URL + "/moved").path, "Second")] if change == "moved" else []
    assert got == [first, *moved]
    calls = await svc.cache.list_webhook_attempts(hook.id, limit=9)
    second = {"erased": "failed", "narrowed": "failed", "moved": "sent", "off": "pending"}[change]
    assert calls[0].status == second


@pytest.mark.parametrize("change", ["events", "project", "conditions", "address", "more events"])
async def test_a_narrowed_webhook_sends_nothing_it_chose_before(
    svc: AggregatorService, sales: Sales, change: str
) -> None:
    hook = await _hook(svc, ["record.created", "record.updated"])
    await sales.write(name="Acme", stage="Lost")
    await sending.queue_events(svc.cache, await svc.cache.get_webhook(hook.id), datetime.now(UTC),
                               day=svc.local_day)  # fmt: skip
    other = str((await svc.create_project("Other")).id)
    given: dict[str, Any] = {
        "events": {"events": ["record.updated"]},
        "project": {"project_id": other},
        "conditions": {"conditions": sales.when("stage", "is", "Won")},
        "address": {"url": URL + "/moved"},
        "more events": {"events": ["record.created", "record.updated", "record.deleted"]},
    }[change]
    await webhooks.update_webhook(svc, hook.id, **given)
    bodies = await _bodies(svc)
    (kept,) = await svc.cache.list_webhook_attempts(hook.id, limit=9)
    if change in ("address", "more events"):
        assert len(bodies) == 1 and kept.status == "sent"
    else:
        assert bodies == [] and kept.status == "failed"
        assert kept.payload == "{}" and "changed to send less" in str(kept.response_excerpt)


@pytest.mark.parametrize("reader", ["webhook", "automation"])
async def test_values_erased_while_a_call_is_written_are_neither_sent_nor_kept(
    svc: AggregatorService,
    receiver: Receiver,
    sales: Sales,
    monkeypatch: pytest.MonkeyPatch,
    reader: str,
) -> None:
    if reader == "webhook":
        await _hook(svc, ["record.created"])
    else:
        await _automation(svc, events=["record.created"], message="{{ record }}")
    await sales.write(name="Acme", stage="Lost")
    store, queue = (
        (type(svc.cache), "add_webhook_attempts")
        if reader == "webhook"
        else (type(svc.cache.automations), "add_automation_runs")
    )
    real, erased = getattr(store, queue), []

    async def erased_first(self: Any, *args: Any, **kw: Any) -> Any:
        """The call is written, with the values; they are erased before it is queued."""
        if not erased:
            erased.append(1)
            await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                         confirm_breaking=True,
                                         removed_values="delete")  # fmt: skip
        return await real(self, *args, **kw)

    monkeypatch.setattr(store, queue, erased_first)
    # The pass that read the values queues nothing; the next one, which may be in the same run,
    # writes the call again without them.
    sent: list[Any] = []
    for _ in range(2):
        sent += await _bodies(svc) if reader == "webhook" else await _texts(svc, receiver)
    assert erased and len(sent) == 1 and "Acme" in str(sent) and "Lost" not in str(sent)
    column, table = (
        ("payload", "webhook_attempts") if reader == "webhook" else ("request", "automation_runs")
    )
    async with svc.cache._db.query(f"SELECT {column} FROM {table}") as cur:
        kept = [str(r[0]) async for r in cur]
    assert len(kept) == 1 and "Lost" not in kept[0]


async def test_a_bulk_archive_of_an_archived_record_is_no_event(
    svc: AggregatorService, sales: Sales
) -> None:
    rid = await sales.write(name="Acme", stage="Won")
    stale = await svc.cache.records.get_record(rid)
    for _ in range(2):  # both read it before either archived it
        async with svc.cache.transaction():
            await records.set_archived(svc, dict(stale), True)
    rows = await svc.cache.records.list_record_events_after(0, limit=9)
    assert [r["op"] for r in rows].count("archive") == 1


async def test_a_type_edit_reads_the_log_before_its_write_block_and_revives_nothing_erased(
    svc: AggregatorService, sales: Sales, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _hook(svc, ["record.updated", "record.deleted"])
    gone = await sales.write(name="Gone", stage="Lost")
    await records.delete_record(svc, gone)
    store, pages = type(svc.cache.records), []
    real = store.list_event_values_of_type

    async def spy(self: Any, type_id: str, *, after_id: int, limit: int) -> Any:
        page = await real(self, type_id, after_id=after_id, limit=limit)
        pages.append(len(page))
        if len(pages) == 2:  # the reads before the write block are done
            await svc.cache._db.execute("UPDATE record_events SET data_json = NULL")
        return page

    monkeypatch.setattr(store, "list_event_values_of_type", spy)
    await record_types.edit_type(svc, sales.deal, _without_stage(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    # All of it, its end, and then in the write block only what is newer: nothing.
    assert pages[0] > 0 and pages[1:] == [0, 0]
    rows = await svc.cache.records.list_record_events_after(0, limit=50)
    assert all(row["data"] is None for row in rows) and "Lost" not in str(rows)


async def test_a_row_written_between_the_two_reads_waits_for_the_next_pass(
    svc: AggregatorService, sales: Sales, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.aggregator.event_context import read_logs

    await svc.add_item(title="First")
    real = svc.cache.list_changes_after

    async def then_more(after: int, *, limit: int) -> Any:
        rows = await real(after, limit=limit)
        await svc.add_item(title="Second")
        await sales.write(name="Third")
        return rows

    monkeypatch.setattr(svc.cache, "list_changes_after", then_more)
    changes, events = await read_logs(svc.cache, 0, 0, limit=50)
    assert len(changes) == 1 and events == []


async def test_a_page_ends_at_its_latest_row_not_its_last() -> None:
    from notesmcp.aggregator.event_context import in_time_order

    # The first item's row was dated again by a later edit of the same request.
    changes = [{"id": 1, "at": "12:00:30"}, {"id": 2, "at": "12:00:20"}]
    events = [{"id": 1, "at": "12:00:25"}, {"id": 2, "at": "12:00:40"}]
    assert in_time_order(changes, events[:1], limit=2) == (changes, events[:1])
    assert in_time_order(changes, events, limit=2) == (changes, events[:1])
