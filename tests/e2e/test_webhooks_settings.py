"""The Webhooks tab: add one, copy its secret, send a signed test, turn it off, delete it."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import threading
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer  # noqa: E402

from notesmcp.aggregator.build import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.cache.unified import UnifiedCache  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE, Server  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
def receiver() -> Iterator[tuple[str, list[tuple[dict[str, str], bytes]]]]:
    got: list[tuple[dict[str, str], bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append((dict(self.headers), body))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"thanks")

        def log_message(self, *args: object) -> None:
            return None

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{http.server_port}/hook", got
    http.shutdown()


@pytest.fixture
async def server(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Server]:
    cache = UnifiedCache(path=":memory:")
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
        yield Server(base_url=f"http://{live.authority}", saved=[])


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
        out["secret"] = page.get_by_label("Signing secret").input_value()
        card = page.locator("[data-wh]")
        out["card"] = card.inner_text()
        card.get_by_role("button", name="Send test").click()
        note = card.locator(".wh-note")
        note.filter(has_text="Test delivered").wait_for()
        out["note"] = note.inner_text()
        card.get_by_role("button", name="Call log").click()
        out["log"] = page.locator(".wh-log").inner_text()
        page.locator("[data-wh] [data-wh-toggle]").click()
        page.locator(".toast-stack", has_text="Turned off: 127.0.0.1").wait_for()
        out["toggle"] = page.locator("[data-wh] [data-wh-toggle]").inner_text()
        page.locator("[data-wh] [data-wh-delete]").click()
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
