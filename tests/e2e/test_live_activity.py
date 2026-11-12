"""Activity, Archive and Item history against real recorded changes (nothing stubbed)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from notesmcp.security import api_keys as ak  # noqa: E402
from notesmcp.security.scope import Actor, acting_as  # noqa: E402
from tests.e2e.test_ui_smoke import (  # noqa: E402
    Seeded,
    _in_browser_thread,
    _launch,
    seeded,  # noqa: F401
)

pytestmark = pytest.mark.e2e

AGENT = Actor(prefix="nmk_laptop", label="claude-laptop", scope="write")
H = {"X-Requested-With": "NotesMCP"}


async def _make_history(seeded: Seeded) -> dict[str, str]:  # noqa: F811
    """An agent edit, an agent archive, a refused write from a read-only key and a human edit."""
    svc = seeded.svc
    edited = await svc.add_item(title="Edited by an agent", is_task=True)
    archived = await svc.add_item(title="Archived by an agent", is_task=True)
    human = await svc.add_item(title="Finished by you", is_task=True)
    with acting_as(AGENT):
        await svc.update_item(edited.id, title="Edited by an agent (v2)")
        await svc.archive_item(archived.id)
    with acting_as(Actor(prefix="local", label="local", scope="admin")):
        await svc.update_item(edited.id, body="Reworded by you")
    await svc.mark_done(human.id)
    minted = await ak.mint(svc.cache, label="ci-agent", scope="read")
    return {
        "edited": str(edited.id),
        "archived": str(archived.id),
        "human": str(human.id),
        "read_token": minted.token,
    }


def _activity(seeded: Seeded, ids: dict[str, str]) -> dict[str, object]:  # noqa: F811
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        refused = page.request.post(
            f"{base}/api/items/{ids['human']}/archive",
            data={},
            headers={**H, "Authorization": f"Bearer {ids['read_token']}"},
        )
        out["refused_status"] = refused.status
        page.goto(f"{base}/activity")
        page.locator("#list .row", has_text="Edited by an agent").first.wait_for()
        out["rows"] = page.locator("#list .row").count()
        page.get_by_label("Kind of change").select_option("refused")
        page.wait_for_timeout(150)
        refused_rows = page.locator("#list .row").all_inner_texts()
        out["refused_rows"] = refused_rows
        out["refused_has_revert"] = page.locator("#list [data-act-revert]").count()
        page.get_by_label("Kind of change").select_option("review")
        page.wait_for_timeout(150)
        out["review_rows"] = page.locator("#list .row").all_inner_texts()
        page.get_by_label("Kind of change").select_option("all")
        page.get_by_label("Action").select_option("mark_done")
        page.wait_for_timeout(150)
        out["done_rows"] = page.locator("#list .row").all_inner_texts()
        with page.expect_download() as download:
            page.get_by_role("button", name="Export CSV").click()
        out["csv"] = Path(str(download.value.path())).read_text(encoding="utf-8").splitlines()
        browser.close()
    return out


async def test_activity_filters_and_exports_real_changes(seeded: Seeded) -> None:  # noqa: F811
    ids = await _make_history(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _activity(seeded, ids))
    assert out["refused_status"] == 403
    refused = " ".join(out["refused_rows"])  # type: ignore[arg-type]
    assert "ci-agent" in refused and out["refused_has_revert"] == 0
    review = " ".join(out["review_rows"])  # type: ignore[arg-type]
    assert "claude-laptop" in review and "ci-agent" not in review
    done = " ".join(out["done_rows"])  # type: ignore[arg-type]
    assert "Finished by you" in done and "claude-laptop" not in done
    csv_lines = out["csv"]
    assert csv_lines[0] == "time,actor,action,item,review"  # type: ignore[index]
    assert len(csv_lines) == 2 and "Finished by you" in csv_lines[1]  # type: ignore[arg-type,index]


def _archive_and_history(seeded: Seeded, ids: dict[str, str]) -> dict[str, object]:  # noqa: F811
    out: dict[str, object] = {}
    base = seeded.base_url
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{base}/archive")
        row = page.locator("tbody tr", has_text="Archived by an agent")
        row.wait_for()
        out["archived_by"] = row.locator("td").nth(2).inner_text().strip()
        page.goto(f"{base}/item/{ids['edited']}")
        page.locator("#hist .hist").first.wait_for()
        out["all"] = page.locator("#hist .hist").count()
        page.get_by_role("button", name="Syncs").click()
        out["syncs"] = page.locator("#hist .hist").all_inner_texts()
        page.get_by_role("button", name="People").click()
        out["people"] = page.locator("#hist .hist").all_inner_texts()
        page.get_by_role("button", name="Agents").click()
        out["agents"] = page.locator("#hist .hist").all_inner_texts()
        browser.close()
    return out


async def test_archive_and_item_history_attribute_real_agent_changes(seeded: Seeded) -> None:  # noqa: F811
    ids = await _make_history(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _archive_and_history(seeded, ids))
    assert str(out["archived_by"]).endswith("claude-laptop")
    assert out["all"] == 3
    assert len(out["syncs"]) == 1 and "NotesMCP" in out["syncs"][0]  # type: ignore[arg-type,index]
    assert len(out["people"]) == 1 and "You" in out["people"][0]  # type: ignore[arg-type,index]
    assert len(out["agents"]) == 1 and "claude-laptop" in out["agents"][0]  # type: ignore[arg-type,index]


def _inbox_keys(seeded: Seeded, titles: dict[str, str]) -> dict[str, object]:  # noqa: F811
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/inbox")
        page.locator("#list .row", has_text="claude-laptop").first.wait_for()
        out["hint"] = page.locator("#inbox-keys").inner_text()
        before = page.locator("#list .row").count()
        page.keyboard.press("a")
        page.wait_for_timeout(300)
        out["a_without_focus"] = page.locator("#list .row").count() == before
        page.keyboard.press("j")
        first = page.locator("#list .row").first.inner_text()
        out["focused"] = "Second edit" in first or "First edit" in first
        page.keyboard.press("a")
        page.locator(".toast.show", has_text="Kept").wait_for()
        page.wait_for_timeout(300)
        page.keyboard.press("j")
        page.keyboard.press("r")
        page.locator(".toast.show", has_text="Reverted").wait_for()
        browser.close()
    return out


async def test_inbox_keys_keep_and_revert_real_agent_changes(seeded: Seeded) -> None:  # noqa: F811
    svc = seeded.svc
    first = await svc.add_item(title="Original one", is_task=True)
    second = await svc.add_item(title="Original two", is_task=True)
    with acting_as(AGENT):
        await svc.update_item(first.id, title="First edit")
        await svc.update_item(second.id, title="Second edit")
    pending = await svc.cache.count_unreviewed_changes()
    assert pending >= 2
    out = await asyncio.to_thread(_in_browser_thread, lambda: _inbox_keys(seeded, {}))
    assert "move" in str(out["hint"]) and out["a_without_focus"] is True and out["focused"] is True
    assert await svc.cache.count_unreviewed_changes() == pending - 2
    titles = {str(i.id): i.title for i in await svc.find_items()}
    kept = [t for t in titles.values() if t in {"First edit", "Second edit"}]
    reverted = [t for t in titles.values() if t in {"Original one", "Original two"}]
    assert len(kept) == 1 and len(reverted) == 1
