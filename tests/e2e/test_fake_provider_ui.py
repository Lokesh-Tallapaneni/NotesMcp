"""A provider registered only in the registry shows with its own name and offers only what it can.

The fake declares completing and reopening but not SET_DUE or SET_BODY: its item has no due row or
body control, the palette offers no Due action, its chip reads its title, and no script throws.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any, ClassVar

import pytest

from tests.databases import make_cache

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.aggregator.build import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.schema import CredentialField, CredentialSchema  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.providers.base import BaseSource  # noqa: E402
from notesmcp.registry import lookup  # noqa: E402
from notesmcp.registry.spec import (  # noqa: E402
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SyncPolicy,
)
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_palette_actions import palette_labels  # noqa: E402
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
    """Declares only completing, so the item page must offer Complete and nothing else."""

    name = "fakeone"
    is_remote = True
    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema] = _SCHEMA
    # The registry refuses a spec whose capabilities the class does not implement.
    completed: ClassVar[set[str]] = set()

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        self.completed.add(external_id)

    async def mark_undone(self, *, external_id: str, external_url: str | None) -> None:
        self.completed.discard(external_id)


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
def fake_registered() -> Iterator[None]:
    with lookup.extended(FAKE_SPEC):
        yield


@pytest.fixture
async def server(fake_registered: None) -> AsyncIterator[str]:
    cache = make_cache(":memory:")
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
        expect(page.locator("#meta")).to_contain_text("Status")
        out["meta"] = page.locator("#meta").inner_text()
        out["due_button"] = page.locator("#due-btn").count()
        out["edit_body_hidden"] = page.locator("#body-view.editable").count() == 0
        out["title_disabled"] = page.locator("#title").is_disabled()
        out["complete"] = page.get_by_role("button", name="Complete").count()
        out["snooze"] = page.get_by_role("button", name="Snooze").count()
        chip = page.locator("#meta .src-tag")
        out["chip_label"] = chip.get_attribute("aria-label")
        out["chip_text"] = chip.inner_text()
        page.keyboard.press("Control+k")
        expect(page.locator("#palette-list .pal-group", has_text="Actions")).to_be_visible()
        out["actions"] = palette_labels(page)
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
    assert "Due" not in out["meta"]
    assert out["title_disabled"] is True
    assert out["complete"] == 1 and out["snooze"] == 0
    assert out["chip_label"] == "Fake One" and out["chip_text"] == "Fake One"
    assert not any(a.startswith("Set due date") for a in out["actions"]), out["actions"]
    assert any(a.startswith("Complete") for a in out["actions"]), out["actions"]
    assert out["tasks_chip"] == "Fake One"
