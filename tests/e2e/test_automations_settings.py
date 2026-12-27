"""The Automations settings tab: add a channel, test it, preview an automation, get its message."""

from __future__ import annotations

import asyncio
import functools
import json
import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from tests.databases import make_cache

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from notesmcp.aggregator.build import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.services import automation_delivery  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE, Server  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e
Got = list[tuple[str, bytes]]


@pytest.fixture
def receiver() -> Iterator[tuple[str, Got]]:
    got: Got = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            got.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def log_message(self, *args: object) -> None:
            return None

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_port}", got
    http.shutdown()


@pytest.fixture
async def server(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Server]:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings(webhooks_allow_private=True)
    store = CredentialStore(cache=cache, master_key="test-master-key")
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    svc.use_automation_runner(functools.partial(automation_delivery.deliver_due, svc))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    async with LiveServer(create_app(service=svc)) as live:
        svc.start_background_sync()
        yield Server(base_url=f"http://{live.authority}", saved=[])


def _wait_for(got: Got, n: int) -> None:
    deadline = time.monotonic() + 20
    while len(got) < n:
        assert time.monotonic() < deadline, f"the receiver got {len(got)} of {n} messages"
        time.sleep(0.05)


def _flow(server: Server, base: str, got: Got) -> dict[str, object]:
    out: dict[str, object] = {}
    complete = (
        "(async (title) => {"
        " const it = await NM.server.items.create({ title: title, is_task: true });"
        " await NM.server.items.edit(it.id, { done: true }); })"
    )
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=automations")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Add a channel").wait_for()
        page.evaluate(complete, "Pay rent")
        page.get_by_role("button", name="Add a channel").click()
        dialog = page.locator("#automation-dialog")
        dialog.locator("summary").click()
        dialog.locator("[name=url]").fill(base + "/bot{{ secrets.bot_token }}/sendMessage")
        dialog.get_by_label("bot token").fill("123:abc")
        dialog.get_by_label("chat id").fill("4242")
        # A secret written into the body gets its own box as you type.
        dialog.locator("[name=body]").fill(
            '{"chat_id": "{{ secrets.chat_id }}", "thread": "{{ secrets.topic }}",'
            ' "text": {{ message | tojson }}}'
        )
        out["topic_box"] = dialog.get_by_label("topic").count()
        dialog.get_by_label("topic").fill("7")
        dialog.get_by_role("button", name="Add channel").click()
        card = page.locator("[data-chan]")
        card.get_by_role("button", name="Send test").click()
        card.locator(".wh-note").filter(has_text="Test sent").wait_for()
        out["secrets_shown"] = "123:abc" in page.content()
        page.get_by_role("button", name="New automation").click()
        dialog.locator("[name=name]").fill("Done tasks")
        dialog.get_by_role("button", name="Preview").click()
        dialog.locator("#auto-try .auto-msg").wait_for()
        out["preview"] = dialog.locator("#auto-try").inner_text()
        # How often the rules matched is drawn by itself, one column a day.
        dialog.locator("#look-back", has_text="in the last 7 days").wait_for()
        out["backtest"] = dialog.locator("#look-back").inner_text()
        dialog.get_by_role("button", name="Save, off").click()
        page.locator(".toast-stack", has_text="Saved, off: Done tasks").wait_for()
        auto = page.locator("[data-auto]")
        out["card"] = auto.inner_text()
        auto.get_by_role("button", name="Turn on").click()
        # Turning on shows what it will do first.
        out["review"] = dialog.inner_text()
        dialog.get_by_role("button", name="Turn on").click()
        page.locator(".toast-stack", has_text="Turned on: Done tasks").wait_for()
        page.evaluate(complete, "File taxes")
        _wait_for(got, 2)
        auto.locator("[data-auto-more]").click()
        page.get_by_role("menuitem", name="History").click()
        page.locator(".wh-log tbody tr").first.wait_for()
        out["history"] = page.locator(".wh-log").inner_text()
        out["overflow"] = page.evaluate(
            "document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        # What an agent set shows as rules, and an edit of the name keeps every one.
        page.evaluate(
            "(id) => NM.server.automations.save({ name: 'Due moves', events: ['item.updated'],"
            " conditions: { groups: [{ rules: ["
            "{ field: 'item.tags', op: 'all_of', value: ['a', 'b'] },"
            "{ field: 'change.fields', op: 'any_of', value: ['due_at'] }] }] },"
            " message: '{{ item.title }}', channel_id: id })",
            page.locator("[data-chan]").get_attribute("data-chan"),
        )
        page.reload()
        draft = page.locator("[data-auto]", has_text="Due moves")
        draft.locator("[data-auto-more]").click()
        page.get_by_role("menuitem", name="Edit").click()
        out["rules"] = dialog.locator(".rule-row").count()
        out["tags"] = dialog.locator(".rule-row").nth(0).locator(".pill").count()
        out["picked"] = dialog.locator(".rule-row").nth(1).locator(".pill").inner_text()
        dialog.locator("[name=name]").fill("Due dates moved")
        dialog.get_by_role("button", name="Save").click()
        page.locator(".toast-stack", has_text="Saved: Due dates moved").wait_for()
        out["kept"] = page.evaluate(
            "NM.server.automations.list().then(r => r.items"
            ".filter(a => a.name === 'Due dates moved')[0].conditions)"
        )
        browser.close()
    return out


async def test_a_channel_and_an_automation_are_set_up_tried_and_deliver(
    server: Server, receiver: tuple[str, Got]
) -> None:
    base, got = receiver
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(server, base, got))
    assert out["topic_box"] == 1
    assert out["secrets_shown"] is False
    assert "Your newest matching event:" in str(out["preview"])
    assert "completed Pay rent" in str(out["preview"])
    assert "1 message in the last 7 days" in str(out["backtest"])
    assert "Off" in str(out["card"]) and "Task completed" in str(out["card"])
    assert out["overflow"] is False
    test_path, test_body = got[0]
    assert test_path == "/bot123:abc/sendMessage"
    assert json.loads(test_body)["chat_id"] == "4242"
    path, body = got[1]
    sent = json.loads(body)
    assert path == "/bot123:abc/sendMessage" and sent["thread"] == "7"
    # Turning it on sends only what happens from then on: Pay rent, done before, is not sent.
    assert "File taxes" in sent["text"] and "Pay rent" not in sent["text"]
    assert "Delivered" in str(out["history"])
    assert "Turn on Done tasks?" in str(out["review"]) and "completed" in str(out["review"])
    assert (out["rules"], out["tags"]) == (2, 2) and "Due date" in str(out["picked"])
    assert out["kept"] == {
        "match": "all",
        "groups": [
            {
                "match": "all",
                "rules": [
                    {"field": "item.tags", "op": "all_of", "value": ["a", "b"]},
                    {"field": "change.fields", "op": "any_of", "value": ["due_at"]},
                ],
            }
        ],
    }
