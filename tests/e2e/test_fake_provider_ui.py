"""A provider registered only in the registry shows with its own name and offers only what it can.

The fake declares completing and reopening but not SET_DUE or SET_BODY: its item has no due or
body control, the palette offers no Due action, its chip reads its title, and no script throws.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any, ClassVar

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.aggregator.registry import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.cache.unified import UnifiedCache  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.schema import CredentialField, CredentialSchema  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.registry import lookup  # noqa: E402
from notesmcp.registry.builtins import BUILTINS  # noqa: E402
from notesmcp.registry.spec import (  # noqa: E402
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SyncPolicy,
)
from notesmcp.sources.base import BaseSource  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import LiveServer, _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

_SCHEMA = CredentialSchema(
    source="fakeone",
    title="Fake One",
    fields=(
        CredentialField(
            key="token",
            env_var="NOTESMCP_FAKEONE_TOKEN",
            label="Token",
            kind="secret",
            required=True,
        ),
    ),
)


class _FakeOne(BaseSource):
    name = "fakeone"
    is_remote = True
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = _SCHEMA


def _load() -> type[ProviderClass]:
    return _FakeOne


FAKE_SPEC = ProviderSpec(
    name="fakeone",
    title="Fake One",
    display=Display(short_code="FK"),
    credentials=_SCHEMA,
    load_source=_load,
    capabilities=frozenset({Capability.MARK_DONE, Capability.MARK_UNDONE}),
    sync=SyncPolicy(stale_secs=600, ratelimit_floor=0),
)


@pytest.fixture
def fake_registered(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(lookup, "_SPECS", lookup._index((*BUILTINS, FAKE_SPEC)))
    yield


@pytest.fixture
async def server(fake_registered: None) -> AsyncIterator[str]:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key="k")
    sources = await build_sources(
        names=["local", "fakeone"], cache=cache, settings=settings, credential_store=store
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    await cache.upsert_item(
        id="fk1",
        source="fakeone",
        external_id="F-7",
        title="A fake task",
        body="Body from the fake",
        is_task=True,
    )
    async with LiveServer(create_app(service=svc)) as live:
        yield f"http://{live.authority}"


def _flow(base: str) -> dict[str, Any]:
    out: dict[str, Any] = {"errors": []}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.on("pageerror", lambda e: out["errors"].append(str(e)))
        page.goto(f"{base}/item/fk1")
        expect(page.locator("#title-h")).to_have_text("A fake task")
        expect(page.locator("#meta")).to_contain_text("Due")
        out["due_button"] = page.locator("#due-btn").count()
        out["edit_body_hidden"] = page.locator("#edit-body").is_hidden()
        out["title_disabled"] = page.locator("#title").is_disabled()
        out["complete"] = page.get_by_role("button", name="Complete").count()
        out["snooze"] = page.get_by_role("button", name="Snooze").count()
        chip = page.locator("#meta .src-tag")
        out["chip_label"] = chip.get_attribute("aria-label")
        out["chip_text"] = chip.inner_text()
        page.keyboard.press("Control+k")
        expect(page.locator("#palette-list .pal-group", has_text="Actions")).to_be_visible()
        # One read of every row: the palette re-renders as its data arrives, so rows read one at
        # a time can vanish between the count and the read.
        rows = page.locator("#palette-list .pal-row").all_inner_texts()
        out["actions"] = [text.split("\n")[0] for text in rows]
        page.keyboard.press("Escape")
        page.goto(f"{base}/tasks")
        expect(page.locator(".task", has_text="A fake task").first).to_be_visible()
        out["tasks_chip"] = (
            page.locator(".task", has_text="A fake task").first.locator(".src-tag").inner_text()
        )
        browser.close()
    return out


async def test_a_fake_providers_item_offers_only_what_its_spec_declares(server: str) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _flow(server))
    assert out["errors"] == []
    assert out["due_button"] == 0 and out["edit_body_hidden"] is True
    assert out["title_disabled"] is True
    assert out["complete"] == 1 and out["snooze"] == 0
    assert out["chip_label"] == "Fake One" and out["chip_text"] == "Fake One"
    assert not any(a.startswith("Set due date") for a in out["actions"]), out["actions"]
    assert any(a.startswith("Complete") for a in out["actions"]), out["actions"]
    assert out["tasks_chip"] == "Fake One"
