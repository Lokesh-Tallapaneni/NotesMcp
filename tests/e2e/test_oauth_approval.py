"""The approval page in a browser: the owner sets limits, presses Allow, and is back in the app."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from veloce import LiveServer, Veloce  # noqa: E402

from notesmcp.config import Settings  # noqa: E402
from notesmcp.security import api_keys as ak  # noqa: E402
from notesmcp.services import connected_apps  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.oauth_helpers import PUBLIC_URL, RESOURCE  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402
from tests.web.test_oauth_flow import _ask  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
async def oauth_server(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[LiveServer]:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    svc = await _build_aggregator()
    await svc.create_project("Acme")
    async with LiveServer(create_app(service=svc, settings=Settings(public_url=PUBLIC_URL))) as s:
        yield s


@pytest.fixture
async def callback() -> AsyncIterator[str]:
    """The app's own site, on another origin."""
    app = Veloce()

    @app.get("/cb")
    async def back() -> dict[str, bool]:
        return {"ok": True}

    async with LiveServer(app) as site:
        yield f"http://{site.authority}/cb"


def _flow(base: str, asked: str, callback: str) -> dict[str, object]:
    problems: list[str] = []
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: problems.append(str(e)))
        page.goto(base + asked)
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Allow").wait_for()
        page.get_by_label("Name in NotesMCP").fill("Claude on my phone")
        page.locator("input[name=scope][value=read]").check()
        page.get_by_text("Limit to some projects or actions").click()
        page.get_by_role("button", name="Add a project").click()
        page.locator("[data-limit-project]").select_option(label="Acme")
        wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        page.get_by_role("button", name="Allow").click()
        try:
            page.wait_for_url(lambda url: url.startswith(callback), timeout=5000)
        except sync_api.TimeoutError as err:
            shown = page.locator("[data-form-err]").all_inner_texts()
            raise AssertionError((page.url, shown, problems)) from err
        where = page.url
        browser.close()
    return {"where": where, "problems": problems, "wide": wide}


async def test_allow_reaches_the_other_site(oauth_server: LiveServer, callback: str) -> None:
    base = f"http://{oauth_server.authority}"
    async with httpx.AsyncClient() as http:
        made = await http.post(
            f"{base}/register", json={"redirect_uris": [callback], "client_name": "Claude"}
        )
    asked = _ask(made.json()["client_id"], redirect_uri=callback)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(base, asked, callback))
    assert parse_qs(urlsplit(str(out["where"])).query)["code"]
    assert [p for p in out["problems"] if "favicon" not in p] == []
    assert out["wide"] == 0
    (key,) = await ak.list_keys(oauth_server.app.state.service.cache)
    assert (key.label, key.scope) == ("Claude on my phone", "read")
    assert [access for _, access in key.projects] == ["read"]


def _app_that_opens_itself(base: str, asked: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.set_default_timeout(8000)
        page.goto(base + asked)
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        allow = page.get_by_role("button", name="Allow")
        page.get_by_label("Name in NotesMCP").wait_for()
        out["said"] = page.locator("main, body").first.inner_text()
        above = page.locator(".choices").bounding_box()
        below = page.locator(".mint-limits").bounding_box()
        assert above and below
        out["gap"] = below["y"] - above["y"] - above["height"]
        page.get_by_text("Limit to some projects or actions").click()
        page.get_by_label("Only some actions").check()
        allow.click()
        out["refused"] = page.locator("[data-form-err]").inner_text()
        page.get_by_label("Comments").check()
        allow.click()
        page.locator("[data-approve-done]").wait_for()
        out["done"] = page.locator("[data-approve-done]").inner_text()
        out["buttons"] = page.get_by_role("button").count()
        browser.close()
    return out


async def test_an_app_without_a_page_leaves_an_ending(oauth_server: LiveServer) -> None:
    base, back = f"http://{oauth_server.authority}", "cursor://anysphere/cb"
    async with httpx.AsyncClient() as http:
        made = await http.post(
            f"{base}/register", json={"redirect_uris": [back], "client_name": "Cursor"}
        )
    asked = _ask(made.json()["client_id"], redirect_uri=back)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _app_that_opens_itself(base, asked))
    said = str(out["said"])
    assert "Only allow this if you just started it" in said
    assert "archives and deletes" in said and "apply at once" in said
    assert "every project" in said
    assert float(str(out["gap"])) >= 8
    assert out["refused"] == "Tick at least one more action, or choose Read only."
    assert "Allowed" in str(out["done"]) and "close this page" in str(out["done"])
    assert out["buttons"] == 0
    (key,) = await ak.list_keys(oauth_server.app.state.service.cache)
    assert key.scope == "write"


def _limits_that_are_gone(base: str, asked: str) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.set_default_timeout(8000)
        page.goto(base + asked)
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_label("Name in NotesMCP").wait_for()
        rows = page.locator("[data-limit-project]")
        out["picked"] = [
            rows.nth(i).locator("option:checked").inner_text() for i in range(rows.count())
        ]
        page.get_by_role("button", name="Allow").click()
        page.wait_for_function("() => document.querySelector('[data-form-err]').textContent")
        out["error"] = page.locator("[data-form-err]").inner_text()
        browser.close()
    return out


@pytest.mark.parametrize("gone", ["archived", "deleted"])
async def test_lost_projects_never_become_others(oauth_server: LiveServer, gone: str) -> None:
    svc = oauth_server.app.state.service
    base, back = f"http://{oauth_server.authority}", "cursor://anysphere/cb"
    async with httpx.AsyncClient() as http:
        made = await http.post(f"{base}/register", json={"redirect_uris": [back]})
    client_id = made.json()["client_id"]
    old = await svc.create_project("Old")
    await connected_apps.connect(
        svc,
        client_id=client_id,
        redirect_uri=back,
        resource=RESOURCE,
        label="Cursor",
        scope="read",
        projects=[(old.id, "read")],
        action_groups=None,
        known_actions=frozenset(),
    )
    if gone == "archived":
        await svc.archive_project(old.id)
    else:
        await svc.cache._db.execute("DELETE FROM api_key_projects")
    asked = _ask(client_id, redirect_uri=back)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _limits_that_are_gone(base, asked))
    assert out["picked"] == (["Old (archived)"] if gone == "archived" else [])
    assert out["error"]
    assert len([k for k in await ak.list_keys(svc.cache) if not k.revoked_at]) == 1
