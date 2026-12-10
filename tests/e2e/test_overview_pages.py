# ruff: noqa: F811
"""Overview pages (Projects, Tags, Tree, Map) say what a row is in words a reader can act on."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _due_in_days(seeded: Seeded, item_id: str, days: int) -> None:
    """Set a due date directly: the write path refuses a date in the past."""
    when = seeded.svc.local_day.now() + timedelta(days=days)
    await seeded.svc.cache._require_conn().execute(
        "UPDATE items SET due_at = ? WHERE id = ?", (when.isoformat(), item_id)
    )


def _next_due_cells(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        for name in ("Behind", "Ahead"):
            cell = page.locator("#list tr", has_text=name).locator("td").nth(6)
            expect(cell).to_contain_text(f"{name} task")
            out[name] = {
                "text": cell.inner_text(),
                "first": cell.locator("span").first.get_attribute("class"),
            }
        browser.close()
    return out


async def test_an_overdue_next_due_reads_as_overdue_first(seeded: Seeded) -> None:
    for name, days in (("Behind", -3), ("Ahead", 4)):
        project = await seeded.svc.create_project(name)
        task = await seeded.svc.add_item(title=f"{name} task", is_task=True, project_id=project.id)
        await _due_in_days(seeded, str(task.id), days)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _next_due_cells(seeded))
    # It showed "Fri 20 Nov" in grey after the title, like a date still to come.
    assert out["Behind"]["first"] == "due-over"
    assert out["Behind"]["text"].startswith("3 days overdue")
    assert out["Ahead"]["first"] == "meta nums"
    assert "overdue" not in out["Ahead"]["text"]


def _tags_table(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/tags")
        row = page.locator("#list tr", has_text="#ops")
        expect(row).to_be_visible()
        out = {
            "heads": page.locator("#list th").all_inner_texts(),
            "chips": page.locator("#list .src-tag").all_inner_texts(),
            "cells": row.locator("td").count(),
        }
        browser.close()
    return out


async def test_tags_name_no_source_while_only_one_is_connected(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Rotate keys", is_task=True, tags=["ops"])
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tags_table(seeded))
    # Each row carried a bare short code chip that named nothing a reader knows.
    assert out["chips"] == []
    assert "Comes from" not in out["heads"]
    assert out["cells"] == len(out["heads"])
