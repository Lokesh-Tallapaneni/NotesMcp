# ruff: noqa: E501
"""A record type's name reads in words wherever the Records pages show it (remaining work B4)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef  # noqa: E402
from notesmcp.services import record_types, records  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e


def _type(name: str, *fields: FieldDef) -> RecordTypeDef:
    return RecordTypeDef(
        name=name,
        purpose="",
        fields=(FieldDef("name", FieldKind.TEXT, required=True), *fields),
        summary_fields=("name",),
        key_fields=("name",),
        mode="enforce",
    )


@pytest.fixture
async def world() -> AsyncIterator[dict[str, Any]]:
    svc = await _build_aggregator()
    project = str((await svc.create_project("Sales")).id)
    await record_types.define_type(svc, project, _type("CRM_contact"), author="seed")
    contact = FieldDef("contact", FieldKind.REFERENCE, target_type="CRM_contact")
    await record_types.define_type(svc, project, _type("review_deal", contact), author="seed")
    ann = await records.write_record(
        svc, project, "CRM_contact", {"name": "Ann"}, upsert=False, author="seed"
    )
    ann_id = str(ann.record["id"])
    deal = await records.write_record(
        svc,
        project,
        "review_deal",
        {"name": "Acme renewal", "contact": ann_id},
        upsert=False,
        author="seed",
    )
    async with LiveServer(create_app(service=svc)) as server:
        yield {
            "base": f"http://{server.authority}",
            "project": project,
            "ann": ann_id,
            "deal": str(deal.record["id"]),
        }


def _read(world: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        base = world["base"]
        page.goto(f"{base}/records")
        expect(page.locator("[data-type-link]")).to_have_count(2)
        out["overview"] = sorted(page.locator("[data-type-link]").all_inner_texts())
        page.goto(f"{base}/records/{world['project']}/review_deal")
        expect(page.locator("#records-title")).to_have_text("Review deal")
        out["search"] = page.locator("#rec-q").get_attribute("placeholder")
        page.locator("#rec-new").click()
        out["dialog"] = page.locator("#record-dialog-title").inner_text()
        out["picker"] = page.locator("[data-ref=contact]").get_attribute("placeholder")
        page.locator("#f-name").fill("Beta renewal")
        page.locator("#record-save").click()
        toast = page.locator(".toast-stack .toast").last
        toast.wait_for()
        out["toast"] = toast.inner_text()
        page.goto(f"{base}/records/{world['project']}/CRM_contact")
        expect(page.locator("#records-title")).to_have_text("CRM contact")
        page.locator("#rec-new").click()
        out["acronym_dialog"] = page.locator("#record-dialog-title").inner_text()
        page.keyboard.press("Escape")
        page.goto(f"{base}/record/{world['deal']}")
        expect(page.locator("#sub a").first).to_be_visible()
        out["breadcrumb"] = page.locator("#sub a").first.inner_text()
        page.goto(f"{base}/record/{world['ann']}")
        expect(page.locator('[data-section="pointed-by"]')).to_be_visible()
        out["pointed_by"] = page.locator('[data-section="pointed-by"] .meta').first.inner_text()
        browser.close()
    return out


async def test_a_type_name_reads_in_words(world: dict[str, Any]) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _read(world))
    assert out["overview"] == ["CRM contact", "Review deal"]
    assert out["search"] == "Search review deal"
    assert out["dialog"] == "New review deal"
    assert out["picker"] == "Find CRM contact"
    assert out["toast"].startswith("Added Review deal: Beta renewal")
    assert out["acronym_dialog"] == "New CRM contact"
    assert out["breadcrumb"] == "Review deal"
    assert out["pointed_by"].startswith("Review deal · Contact")
