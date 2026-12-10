# ruff: noqa: E501, F811
"""A note's title starts at the content edge, and the attachments count sits beside its heading (review NOTES-17, NOTES-18)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _edges(seeded: Seeded, note_id: str, task_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/item/{note_id}")
        expect(page.locator("#title")).to_have_value("Platform handbook")
        page.locator("#att-file").set_input_files(
            [{"name": "a.txt", "mimeType": "text/plain", "buffer": b"a"}]
        )
        expect(page.locator("#att-count")).to_have_text("1 file")
        out["note"] = page.evaluate(
            """() => {
              const title = document.getElementById('title'), meta = document.getElementById('meta');
              const pad = parseFloat(getComputedStyle(title).paddingLeft) + parseFloat(getComputedStyle(title).borderLeftWidth);
              const head = document.getElementById('h-att').getBoundingClientRect();
              const count = document.getElementById('att-count').getBoundingClientRect();
              return {
                text_x: title.getBoundingClientRect().left + pad,
                meta_x: meta.getBoundingClientRect().left,
                count_gap: count.left - head.left,
                head_width: document.querySelector('#attachments .section-head').getBoundingClientRect().width,
              };
            }"""
        )
        page.goto(f"{seeded.base_url}/item/{task_id}")
        expect(page.locator("#title")).to_have_value("Renew the certificate")
        out["task_ring"] = page.locator("#title-st svg").is_visible()
        browser.close()
    return out


async def test_a_note_title_lines_up_and_the_file_count_sits_by_its_heading(seeded: Seeded) -> None:
    note = await seeded.svc.add_item(title="Platform handbook", body="text", is_task=False)
    task = await seeded.svc.add_item(title="Renew the certificate", is_task=True)
    out = await asyncio.to_thread(
        _in_browser_thread, lambda: _edges(seeded, str(note.id), str(task.id))
    )
    note_out = out["note"]
    assert abs(note_out["text_x"] - note_out["meta_x"]) <= 2
    assert note_out["count_gap"] < note_out["head_width"] / 3
    assert out["task_ring"] is True
