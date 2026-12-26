"""Automations and webhooks react to records: every event once, on typed joined conditions."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from notesmcp.aggregator.outbound_webhooks import deliver_due
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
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
