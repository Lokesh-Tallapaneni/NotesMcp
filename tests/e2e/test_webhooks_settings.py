"""The Webhooks tab: add one, copy its secret, send a signed test, turn it off, delete it."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from tests.databases import make_cache

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from notesmcp.aggregator.build import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE, Server  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e
Got = list[tuple[dict[str, str], bytes]]
# The status each receiver answers with, by its list of requests; a test flips it to 500.
RECEIVERS: dict[int, dict[str, int]] = {}


@pytest.fixture
def receiver() -> Iterator[tuple[str, list[tuple[dict[str, str], bytes]]]]:
    got: list[tuple[dict[str, str], bytes]] = []
    answer = {"status": 200}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append((dict(self.headers), body))
            self.send_response(answer["status"])
            self.end_headers()
            self.wfile.write(b"thanks")

        def log_message(self, *args: object) -> None:
            return None

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    RECEIVERS[id(got)] = answer
    yield f"http://127.0.0.1:{http.server_port}/hook", got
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
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    async with LiveServer(create_app(service=svc)) as live:
        svc.start_background_sync()
        yield Server(base_url=f"http://{live.authority}", saved=[])


def _pick(page: Any, choice: str) -> None:
    """Choose ``choice`` from the webhook card's ⋯ menu."""
    page.locator("[data-wh] [data-wh-more]").click()
    page.get_by_role("menuitem", name=choice).click()


def _flow(server: Server, url: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=webhooks")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Add a webhook").click()
        dialog = page.locator("#webhook-dialog")
        dialog.locator("[name=url]").fill(url)
        for box in dialog.locator("[name=events]").all():
            box.uncheck()
        dialog.get_by_role("button", name="Add webhook").click()
        out["no_events"] = dialog.locator("#webhook-form-err").inner_text()
        dialog.get_by_label("Task completed").check()
        dialog.get_by_role("button", name="Add webhook").click()
        out["secret"] = page.get_by_label("Signing secret", exact=True).input_value()
        card = page.locator("[data-wh]")
        out["card"] = card.inner_text()
        card.get_by_role("button", name="Send test").click()
        note = card.locator(".wh-note")
        note.filter(has_text="Test delivered").wait_for()
        out["note"] = note.inner_text()
        card.get_by_role("button", name="Call log").click()
        out["log"] = page.locator(".wh-log").inner_text()
        _pick(page, "Turn off")
        page.locator(".toast-stack", has_text="Turned off: 127.0.0.1").wait_for()
        page.locator("[data-wh] [data-wh-more]").click()
        out["toggle"] = page.locator("#row-menu [role=menuitem]").nth(1).inner_text()
        page.get_by_role("menuitem", name="Delete…").click()
        out["confirm"] = dialog.locator("h2").inner_text()
        dialog.get_by_role("button", name="Delete webhook").click()
        page.locator(".empty", has_text="No webhooks yet.").wait_for()
        out["overflow"] = page.evaluate(
            "document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        browser.close()
    return out


async def test_a_webhook_is_added_tested_turned_off_and_deleted(
    server: Server, receiver: tuple[str, list[tuple[dict[str, str], bytes]]]
) -> None:
    url, got = receiver
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(server, url))
    assert out["no_events"] == "Pick at least one event."
    assert "Task completed · Every project" in str(out["card"])
    assert str(out["note"]).startswith("Test delivered: HTTP 200 in ")
    assert out["log"] == "Nothing sent yet."
    assert out["toggle"] == "Turn on"
    assert out["confirm"] == "Delete the webhook to 127.0.0.1?"
    assert out["overflow"] is False
    ((headers, body),) = got
    assert headers["X-NotesMCP-Event"] == "ping"
    secret = str(out["secret"]).encode()
    expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    assert headers["X-NotesMCP-Signature"] == expected


def _wait_for(got: list[object], n: int) -> None:
    deadline = time.monotonic() + 20
    while len(got) < n:
        assert time.monotonic() < deadline, f"the receiver got {len(got)} of {n} deliveries"
        time.sleep(0.05)


def _events(got: list[tuple[dict[str, str], bytes]]) -> list[str]:
    return [h["X-NotesMCP-Event"] for h, _ in got]


def _deliveries(
    server: Server, url: str, got: list[tuple[dict[str, str], bytes]]
) -> dict[str, object]:
    answer = RECEIVERS[id(got)]
    out: dict[str, object] = {}
    write = (
        "(async (n) => { const ids = []; for (let i = 0; i < n; i++) {"
        " const it = await NM.server.items.create({ title: 'Pay rent ' + i, is_task: true });"
        " await NM.server.items.edit(it.id, { done: true }); ids.push(it.id); } return ids; })"
    )
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=webhooks")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Add a webhook").click()
        dialog = page.locator("#webhook-dialog")
        dialog.locator("[name=url]").fill(url)
        dialog.get_by_role("button", name="Add webhook").click()
        secret = page.get_by_label("Signing secret", exact=True).input_value()
        page.evaluate(write, 1)
        _wait_for(got, 2)
        out["events"] = _events(got)
        out["signed"] = (
            got[0][0]["X-NotesMCP-Signature"]
            == "sha256=" + hmac.new(secret.encode(), got[0][1], hashlib.sha256).hexdigest()
        )
        card = page.locator("[data-wh]")
        card.get_by_role("button", name="Call log").click()
        out["log"] = page.locator(".wh-log").inner_text()
        _pick(page, "Edit")
        for box in dialog.locator("[name=events]").all():
            box.uncheck()
        dialog.get_by_label("Task completed").check()
        dialog.get_by_role("button", name="Save").click()
        page.locator(".toast-stack", has_text="Webhook saved: 127.0.0.1").wait_for()
        out["edited"] = page.locator("[data-wh]").inner_text()
        answer["status"] = 500
        page.evaluate(write, 10)
        _wait_for(got, 12)
        out["after_failures"] = _events(got)[2:]
        page.reload()
        page.locator("[data-wh]").wait_for()
        out["chip"] = page.locator("#webhooks-off").inner_text()
        out["off"] = page.locator("[data-wh]").inner_text()
        answer["status"] = 200
        _pick(page, "Turn on")
        page.locator(".toast-stack", has_text="Turned on: 127.0.0.1").wait_for()
        _wait_for(got, 22)
        out["resent"] = len({b for _, b in got[12:]})
        page.reload()
        page.locator("[data-wh]").wait_for()
        out["chip_after"] = page.locator("#webhooks-off").count()
        out["on"] = page.locator("[data-wh]").inner_text()
        browser.close()
    return out


async def test_changes_reach_the_receiver_and_a_failing_one_is_turned_off_then_catches_up(
    server: Server, receiver: tuple[str, list[tuple[dict[str, str], bytes]]]
) -> None:
    url, got = receiver
    out = await asyncio.to_thread(_in_browser_thread, lambda: _deliveries(server, url, got))
    assert out["events"] == ["item.created", "item.completed"]
    assert out["signed"] is True
    log = str(out["log"])
    assert "Item created" in log and "Task completed" in log and "Delivered · HTTP 200" in log
    assert "Task completed · Every project" in str(out["edited"])
    assert out["after_failures"] == ["item.completed"] * 10, "the edit dropped item.created"
    assert out["chip"] == "1 webhook is off after failed deliveries"
    assert "Off after 10 failed deliveries: the receiver answered HTTP 500" in str(out["off"])
    assert out["resent"] == 10, "turning it on sends the ten it could not deliver"
    assert out["chip_after"] == 0
    assert "On · last delivered" in str(out["on"])


def _menu(server: Server, url: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=webhooks")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Add a webhook").click()
        dialog = page.locator("#webhook-dialog")
        dialog.locator("[name=url]").fill(url)
        dialog.get_by_role("button", name="Add webhook").click()
        first = page.get_by_label("Signing secret", exact=True).input_value()
        card = page.locator("[data-wh]")
        out["buttons"] = card.locator(".wh-actions button:visible").all_inner_texts()
        card.get_by_role("button", name="Actions for 127.0.0.1").click()
        out["choices"] = page.locator("#row-menu [role=menuitem]").all_inner_texts()
        page.get_by_role("menuitem", name="New secret…").click()
        out["question"] = dialog.locator("h2").inner_text()
        dialog.get_by_role("button", name="Cancel").click()
        out["kept"] = page.get_by_label("Signing secret", exact=True).input_value() == first
        card.get_by_role("button", name="Actions for 127.0.0.1").click()
        page.get_by_role("menuitem", name="New secret…").click()
        dialog.get_by_role("button", name="Make a new secret").click()
        page.locator(".toast-stack", has_text="New secret for: 127.0.0.1").wait_for()
        sync_api.expect(page.get_by_label("Signing secret", exact=True)).not_to_have_value(first)
        out["changed"] = page.get_by_label("Signing secret", exact=True).input_value() != first
        browser.close()
    return out


async def test_webhook_actions_sit_in_a_menu_and_a_new_secret_asks_first(
    server: Server, receiver: tuple[str, list[tuple[dict[str, str], bytes]]]
) -> None:
    url, _got = receiver
    out = await asyncio.to_thread(_in_browser_thread, lambda: _menu(server, url))
    assert out["buttons"] == ["Send test", "Call log", ""]
    assert out["choices"] == ["Edit", "Turn off", "New secret…", "Delete…"]
    assert out["question"] == "Make a new signing secret for 127.0.0.1?"
    assert out["kept"] is True
    assert out["changed"] is True


def _slow_rotation(server: Server, url: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=webhooks")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Add a webhook").click()
        dialog = page.locator("#webhook-dialog")
        dialog.locator("[name=url]").fill(url)
        dialog.get_by_role("button", name="Add webhook").click()
        page.get_by_label("Signing secret", exact=True).wait_for()
        held: list[Any] = []
        page.route("**/secret**", lambda route: held.append(route))
        _pick(page, "New secret…")
        dialog.get_by_role("button", name="Make a new secret").click()
        page.wait_for_function("() => document.querySelector('[data-wh-secret-go]').disabled")
        dialog.get_by_role("button", name="Cancel").click()
        # Asking again while the first request runs cannot start a second one.
        _pick(page, "New secret…")
        out["again_enabled"] = dialog.locator("[data-wh-secret-go]").is_enabled()
        dialog.get_by_role("button", name="Cancel").click()
        _pick(page, "Edit")
        dialog.locator("#webhook-form").wait_for()
        held[0].continue_()
        page.locator(".toast-stack", has_text="New secret for: 127.0.0.1").wait_for()
        # A dialog leaves with a short exit animation; wait past it.
        page.wait_for_timeout(400)
        out["edit_open"] = (
            dialog.evaluate("d => d.open") and dialog.locator("#webhook-form").count()
        )
        out["requests"] = len(held)
        browser.close()
    return out


async def test_a_slow_new_secret_neither_repeats_nor_closes_another_dialog(
    server: Server, receiver: tuple[str, list[tuple[dict[str, str], bytes]]]
) -> None:
    url, _got = receiver
    out = await asyncio.to_thread(_in_browser_thread, lambda: _slow_rotation(server, url))
    assert out == {"again_enabled": False, "edit_open": 1, "requests": 1}, out
