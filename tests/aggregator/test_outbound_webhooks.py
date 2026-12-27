"""Outbound webhooks: each change is queued once from the change log, signed, retried, and a
webhook that keeps failing is turned off and later resumes with nothing lost (feature #9)."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.outbound_webhooks import deliver_due, queue_events, send
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.core.change_log import WEBHOOK_EVENTS
from notesmcp.core.clock import LocalDay
from notesmcp.core.errors import ValidationError
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.public_url import NOT_PUBLIC
from notesmcp.services import comments
from notesmcp.services import outbound_webhooks as webhooks
from tests.databases import make_cache

URL = "http://127.0.0.1:8099/hook"


async def _service(**settings: Any) -> AggregatorService:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    chosen = Settings(**{"webhooks_allow_private": True, **settings})
    store = CredentialStore(cache=cache, master_key="webhook-test-master-key")
    sources = await build_sources(
        names=["local"], cache=cache, settings=chosen, credential_store=store
    )
    return AggregatorService(cache=cache, sources=sources, settings=chosen, credential_store=store)


class Receiver:
    """A fake receiver: records each request and answers with ``status``."""

    def __init__(self, status: int = 200, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.headers = headers or {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, headers=self.headers, text="ok" * 400)

    @property
    def events(self) -> list[str]:
        return [json.loads(r.content)["event"] for r in self.requests]

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests]


async def _deliver(svc: AggregatorService, receiver: Callable[..., Any], at: datetime) -> int:
    return await deliver_due(
        svc.cache,
        svc.credential_store,
        at,
        allow_private=True,
        day=LocalDay(),
        transport=httpx.MockTransport(receiver),
    )


async def _attempts(svc: AggregatorService, webhook_id: str) -> list[Any]:
    return list(reversed(await svc.cache.list_webhook_attempts(webhook_id, limit=500)))


async def test_each_write_is_delivered_once_signed_with_its_headers() -> None:
    svc = await _service()
    hook, secret = await webhooks.create_webhook(
        svc, url=URL, events=list(WEBHOOK_EVENTS), project_id=None
    )
    item = await svc.add_item(title="Pay rent", is_task=True)
    await svc.update_item(item.id, title="Pay the rent")
    await svc.mark_done(item.id)
    await svc.archive_item(item.id)
    await svc.restore_item(item.id)
    await comments.add_item_comment(
        svc, str(item.id), "Paid", idempotency_key=None, expected_updated_at=None
    )
    receiver = Receiver()
    assert await _deliver(svc, receiver, datetime.now(UTC)) == 6
    assert receiver.events == [
        "item.created",
        "item.updated",
        "item.completed",
        "item.archived",
        "item.restored",
        "comment.created",
    ]
    first = receiver.requests[0]
    assert first.headers["X-NotesMCP-Event"] == "item.created"
    assert first.headers["User-Agent"] == "NotesMCP-Webhooks"
    assert first.headers["Content-Type"] == "application/json"
    expected = "sha256=" + hmac.new(secret.encode(), first.content, hashlib.sha256).hexdigest()
    assert first.headers["X-NotesMCP-Signature"] == expected
    body = receiver.bodies()[1]
    assert body["delivery_id"] == receiver.requests[1].headers["X-NotesMCP-Delivery"]
    assert body["changes"] == {"title": ["Pay rent", "Pay the rent"]}
    assert body["item"]["title"] == "Pay the rent" and body["actor"]["kind"] == "person"
    assert await _deliver(svc, receiver, datetime.now(UTC)) == 0, "nothing is sent twice"
    assert (await svc.cache.get_webhook(hook.id)).last_delivered_at is not None  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("due", "zone"),
    [
        (datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC), "Asia/Kolkata"),
        (datetime(1, 1, 1, tzinfo=UTC), "America/New_York"),
    ],
)
async def test_a_date_no_calendar_day_here_can_show_does_not_hold_up_a_webhook(
    due: datetime, zone: str
) -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    await svc.add_item(title="Someday", is_task=True, due_at=due)
    await svc.add_item(title="Pay rent", is_task=True)
    stored = await svc.cache.get_webhook(hook.id)
    assert stored is not None
    day = LocalDay(ZoneInfo(zone))
    assert await queue_events(svc.cache, stored, datetime.now(UTC), day=day) == 2


async def test_a_webhook_sends_only_its_events_and_its_projects_items() -> None:
    svc = await _service()
    home = await svc.create_project("Home")
    garden = await svc.create_project("Garden", home.id)
    work = await svc.create_project("Work")
    await webhooks.create_webhook(svc, url=URL, events=["item.completed"], project_id=str(home.id))
    sub = await svc.add_item(title="Weed", is_task=True, project_id=garden.id)
    other = await svc.add_item(title="Report", is_task=True, project_id=work.id)
    await svc.mark_done(sub.id)
    await svc.mark_done(other.id)
    receiver = Receiver()
    await _deliver(svc, receiver, datetime.now(UTC))
    assert receiver.events == ["item.completed"]
    assert receiver.bodies()[0]["item_id"] == str(sub.id)


async def test_a_failed_delivery_retries_after_1_5_15_and_30_minutes_then_gives_up() -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    await svc.add_item(title="One", is_task=True)
    receiver = Receiver(status=500)
    now = datetime.now(UTC)
    await _deliver(svc, receiver, now)
    waits = []
    for _ in range(4):
        (attempt,) = await _attempts(svc, hook.id)
        assert attempt.status == "pending"
        waits.append(datetime.fromisoformat(attempt.next_at) - now)
        now = datetime.fromisoformat(attempt.next_at)
        await _deliver(svc, receiver, now - timedelta(seconds=1))
        assert len(receiver.requests) == len(waits), "not sent before its time"
        await _deliver(svc, receiver, now)
    assert waits == [timedelta(minutes=m) for m in (1, 5, 15, 30)]
    (attempt,) = await _attempts(svc, hook.id)
    assert (attempt.status, attempt.attempt, attempt.response_code) == ("failed", 5, 500)
    assert len(attempt.response_excerpt) == 500
    await _deliver(svc, receiver, now + timedelta(days=1))
    assert len(receiver.requests) == 5


async def test_ten_failures_turn_it_off_and_turning_it_on_resumes_with_nothing_lost() -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    for n in range(10):
        await svc.add_item(title=f"Before {n}", is_task=True)
    now = datetime.now(UTC)
    await _deliver(svc, Receiver(status=503), now)
    off = await svc.cache.get_webhook(hook.id)
    assert off is not None and not off.enabled
    assert off.disabled_reason == "the receiver answered HTTP 503"
    assert (await webhooks.failure_counts(svc)) == {hook.id: 10}
    for n in range(3):
        await svc.add_item(title=f"While off {n}", is_task=True)
    quiet = Receiver()
    await _deliver(svc, quiet, now + timedelta(minutes=2))
    assert quiet.requests == [], "a webhook that is off sends nothing"
    back = await webhooks.update_webhook(svc, hook.id, enabled=True)
    assert back.enabled and back.consecutive_failures == 0 and back.disabled_reason is None
    await _deliver(svc, quiet, now + timedelta(minutes=2))
    titles = sorted(b["item"]["title"] for b in quiet.bodies())
    assert titles == sorted(
        [f"Before {n}" for n in range(10)] + [f"While off {n}" for n in range(3)]
    )


async def test_two_runs_reading_the_same_cursor_queue_each_change_once() -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    for n in range(5):
        await svc.add_item(title=f"Item {n}", is_task=True)
    stored = await svc.cache.get_webhook(hook.id)
    assert stored is not None
    now = datetime.now(UTC)
    counts = await asyncio.gather(
        queue_events(svc.cache, stored, now, day=LocalDay()),
        queue_events(svc.cache, stored, now, day=LocalDay()),
    )
    assert sorted(counts) == [0, 5]
    assert len(await _attempts(svc, hook.id)) == 5


async def test_a_webhook_that_is_off_keeps_the_change_log_it_has_not_sent() -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.updated"], project_id=None)
    item = await svc.add_item(title="Old", is_task=True)
    await webhooks.update_webhook(svc, hook.id, enabled=False)
    await svc.update_item(item.id, title="Older")
    later = datetime.now(UTC) + timedelta(days=200)
    await svc.cache.prune_change_log(later)
    assert [c["op"] for c in await svc.cache.list_changes(item_id=str(item.id))] == [
        "update_item",
        "add_item",
    ]
    await webhooks.update_webhook(svc, hook.id, enabled=True)
    receiver = Receiver()
    await _deliver(svc, receiver, later)
    assert receiver.events == ["item.updated"]
    await webhooks.delete_webhook(svc, hook.id)
    await svc.cache.prune_change_log(later)
    assert [c["op"] for c in await svc.cache.list_changes(item_id=str(item.id))] == ["add_item"]


async def test_a_synced_create_and_delete_are_sent_as_the_sources_changes() -> None:
    svc = await _service()
    await webhooks.create_webhook(svc, url=URL, events=list(WEBHOOK_EVENTS), project_id=None)
    store = svc.cache.get_source_store("github")
    await store.upsert_item(external_id="7", title="Issue 7", is_task=True)
    await store.upsert_item(external_id="7", title="Issue 7", is_task=True, done=True)
    await store.remove_by_external_id(["7"])
    receiver = Receiver()
    await _deliver(svc, receiver, datetime.now(UTC))
    assert receiver.events == ["item.created", "item.completed", "item.deleted"]
    deleted = receiver.bodies()[2]
    assert deleted["item"] is None and deleted["actor"] == {"kind": "source", "label": "GitHub"}


async def test_a_redirect_is_not_followed_and_counts_as_a_failure() -> None:
    receiver = Receiver(status=302, headers={"Location": "http://127.0.0.1:8099/elsewhere"})
    result = await send(
        URL, "s", "ping", "d1", b"{}", allow_private=True, transport=httpx.MockTransport(receiver)
    )
    assert result.failure == "redirects are not followed (HTTP 302)"
    assert len(receiver.requests) == 1


async def test_a_private_address_is_refused_unless_the_server_allows_it() -> None:
    svc = await _service(webhooks_allow_private=False)
    with pytest.raises(ValidationError) as refused:
        await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    assert "NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1" in refused.value.reason
    receiver = Receiver()
    result = await send(
        URL, "s", "ping", "d1", b"{}", allow_private=False, transport=httpx.MockTransport(receiver)
    )
    assert result.failure == NOT_PUBLIC and receiver.requests == []


async def test_the_send_goes_to_the_address_that_was_checked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def getaddrinfo(host, port, **kw):  # type: ignore[no-untyped-def]
        return [(2, 1, 6, "", ("93.184.216.34", port))]  # personal-scan: allow

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    receiver = Receiver()
    result = await send(
        "https://hooks.example.com/in",
        "s",
        "ping",
        "d1",
        b"{}",
        allow_private=False,
        transport=httpx.MockTransport(receiver),
    )
    (request,) = receiver.requests
    assert result.failure is None
    assert request.url.host == "93.184.216.34"  # personal-scan: allow
    assert request.headers["Host"] == "hooks.example.com"
    assert request.extensions["sni_hostname"] == "hooks.example.com"


async def test_a_slow_receiver_never_delays_a_write() -> None:
    svc = await _service()
    await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    await svc.add_item(title="First", is_task=True)
    release = asyncio.Event()

    async def slow(request: httpx.Request) -> httpx.Response:
        await release.wait()
        return httpx.Response(200)

    delivering = asyncio.create_task(
        deliver_due(
            svc.cache,
            svc.credential_store,
            datetime.now(UTC),
            allow_private=True,
            day=LocalDay(),
            transport=httpx.MockTransport(slow),
        )
    )
    await asyncio.sleep(0.05)
    await asyncio.wait_for(svc.add_item(title="Second", is_task=True), timeout=2)
    release.set()
    assert await delivering == 2, "the run goes on to the one added while it sent"


async def test_two_creates_at_once_cannot_pass_the_limit_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Before, both counted the webhooks before either was added, and both were kept.
    monkeypatch.setattr(webhooks, "MAX_WEBHOOKS", 1)
    svc = await _service()
    made = await asyncio.gather(
        *(
            webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
            for _ in range(2)
        ),
        return_exceptions=True,
    )
    assert sum(isinstance(m, ValidationError) for m in made) == 1
    assert len(await svc.cache.list_webhooks()) == 1


async def test_a_new_secret_signs_the_next_delivery() -> None:
    svc = await _service()
    hook, old = await webhooks.create_webhook(
        svc, url=URL, events=["item.created"], project_id=None
    )
    _, new = await webhooks.rotate_secret(svc, hook.id)
    assert new != old and new.startswith("whsec_")
    await svc.add_item(title="Signed", is_task=True)
    receiver = Receiver()
    await _deliver(svc, receiver, datetime.now(UTC))
    (request,) = receiver.requests
    expected = "sha256=" + hmac.new(new.encode(), request.content, hashlib.sha256).hexdigest()
    assert request.headers["X-NotesMCP-Signature"] == expected


async def test_a_test_ping_reports_the_answer_and_queues_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    receiver = Receiver(status=404)
    real = webhooks.send_ping

    async def ping(*args: Any, **kwargs: Any) -> Any:
        return await real(*args, **kwargs, transport=httpx.MockTransport(receiver))

    monkeypatch.setattr(webhooks, "send_ping", ping)
    result = await webhooks.send_test(svc, hook.id)
    assert (result.code, result.failure) == (404, "the receiver answered HTTP 404")
    assert receiver.events == ["ping"] and await _attempts(svc, hook.id) == []


@pytest.mark.parametrize(
    ("events", "reason"),
    [
        ([], "events: pick at least one event"),
        (["item.moved"], "events: unknown events: item.moved"),
    ],
)
async def test_a_webhook_needs_known_events(events: list[str], reason: str) -> None:
    svc = await _service()
    with pytest.raises(ValidationError) as refused:
        await webhooks.create_webhook(svc, url=URL, events=events, project_id=None)
    assert str(refused.value) == reason


async def test_deleting_a_webhook_removes_its_secret_and_its_call_log() -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    await svc.add_item(title="Logged", is_task=True)
    await _deliver(svc, Receiver(), datetime.now(UTC))
    await webhooks.delete_webhook(svc, hook.id)
    assert await svc.cache.get_webhook(hook.id) is None
    assert await svc.cache.list_webhook_attempts(hook.id, limit=10) == []
    assert await svc.credential_store.get(f"webhook:{hook.id}", "secret") is None


async def test_one_webhook_gets_its_events_in_the_order_they_happened() -> None:
    svc = await _service()
    await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    for n in range(6):
        await svc.add_item(title=f"Step {n}", is_task=True)
    arrived: list[str] = []

    async def slow_first(request: httpx.Request) -> httpx.Response:
        title = json.loads(request.content)["item"]["title"]
        await asyncio.sleep(0.05 * (6 - int(title.split()[-1])))
        arrived.append(title)
        return httpx.Response(200)

    await deliver_due(
        svc.cache,
        svc.credential_store,
        datetime.now(UTC),
        allow_private=True,
        day=LocalDay(),
        transport=httpx.MockTransport(slow_first),
    )
    assert arrived == [f"Step {n}" for n in range(6)]


async def test_turning_a_webhook_back_on_sends_its_waiting_retries_at_once() -> None:
    svc = await _service()
    hook, _ = await webhooks.create_webhook(svc, url=URL, events=["item.created"], project_id=None)
    for n in range(10):
        await svc.add_item(title=f"Item {n}", is_task=True)
    now = datetime.now(UTC)
    await _deliver(svc, Receiver(status=500), now)
    await webhooks.update_webhook(svc, hook.id, enabled=True)
    back = Receiver()
    await _deliver(svc, back, datetime.now(UTC))
    assert len(back.requests) == 10, "the retries do not wait out their minute"


async def test_a_huge_answer_is_read_only_as_far_as_its_excerpt() -> None:
    served: list[int] = []

    async def endless() -> Any:
        for _ in range(10_000):  # 640 MB if it were all read
            served.append(1)
            yield b"x" * 65_536

    def huge(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=endless())

    result = await send(
        URL, "s", "ping", "d1", b"{}", allow_private=True, transport=httpx.MockTransport(huge)
    )
    assert result.failure == "the receiver answered HTTP 500"
    assert result.excerpt == "x" * 500
    assert len(served) <= 2


async def test_the_answer_is_asked_for_uncompressed() -> None:
    receiver = Receiver()
    await send(
        URL, "s", "ping", "d1", b"{}", allow_private=True, transport=httpx.MockTransport(receiver)
    )
    assert receiver.requests[0].headers["accept-encoding"] == "identity"


async def test_one_run_sends_a_backlog_larger_than_one_batch() -> None:
    # Before, a run sent 32 and left the rest for the next minute.
    from notesmcp.aggregator.outbound_webhooks import SENDS_PER_RUN

    svc = await _service()
    await webhooks.create_webhook(svc, url=URL, events=list(WEBHOOK_EVENTS), project_id=None)
    for n in range(SENDS_PER_RUN + 8):
        await svc.add_item(title=f"item {n}")
    receiver = Receiver()
    assert await _deliver(svc, receiver, datetime.now(UTC)) == SENDS_PER_RUN + 8


async def test_a_failing_receiver_does_not_keep_a_run_going() -> None:
    svc = await _service()
    await webhooks.create_webhook(svc, url=URL, events=list(WEBHOOK_EVENTS), project_id=None)
    await svc.add_item(title="once")
    receiver = Receiver(status=500)
    assert await _deliver(svc, receiver, datetime.now(UTC)) == 0
    assert len(receiver.requests) == 1, "a failed send waits for its retry time"


async def test_a_receiver_that_drips_its_answer_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    # httpx's 10 s limit is per read, so a receiver sending a byte now and then held a send.
    from notesmcp.aggregator import outbound_webhooks

    monkeypatch.setattr(outbound_webhooks, "SEND_SECONDS", 0.2)

    async def drip(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    result = await send(
        URL, "s", "ping", "d1", b"{}", allow_private=True, transport=httpx.MockTransport(drip)
    )
    assert result.failure == "the receiver took over 0 seconds to answer"
