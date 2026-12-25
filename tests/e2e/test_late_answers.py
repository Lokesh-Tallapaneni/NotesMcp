# ruff: noqa: F811
"""What you do while an answer is on its way: it is neither lost nor taken for something else."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import open_display  # noqa: E402
from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: E402, F401
from tests.e2e.test_settings_plain_language import _sign_in  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _browse(flow: Callable[[Any], Any]) -> Any:
    def run() -> Any:
        with sync_api.sync_playwright() as pw:
            browser = _launch(pw)
            page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
            page.set_default_timeout(10_000)
            out = flow(page)
            browser.close()
            return out

    return await asyncio.to_thread(_in_browser_thread, run)


def _hold(page: Any, pattern: str, method: str) -> list[Any]:
    """Keep requests waiting; the test lets each go with ``continue_()``."""
    held: list[Any] = []
    page.route(pattern, lambda r: held.append(r) if r.request.method == method else r.continue_())
    return held


def _wait_held(page: Any, held: list[Any]) -> Any:
    for _ in range(100):
        if held:
            return held.pop(0)
        page.wait_for_timeout(50)
    raise AssertionError("the request was never sent")


async def test_undo_of_a_star_waits_for_the_star_and_is_not_dropped(seeded: Seeded) -> None:
    await seeded.svc.create_project("Starrable")

    def flow(page: Any) -> None:
        page.goto(f"{seeded.base_url}/projects")
        star = page.locator("#list tr", has_text="Starrable").locator("[data-star]")
        star.wait_for()
        held = _hold(page, "**/api/v1/projects?*", "GET")  # the reload after the star is slow
        star.click()
        toast = page.locator(".toast.show", has_text="Starred: Starrable")
        reload = _wait_held(page, held)
        toast.get_by_role("button", name="Undo").click()
        reload.continue_()
        page.unroute("**/api/v1/projects?*")
        expect(page.locator(".toast.show", has_text="Unstarred: Starrable")).to_be_visible()
        expect(star).to_have_attribute("aria-pressed", "false")

    await _browse(flow)


async def test_the_opposite_click_waits_for_the_first_star(seeded: Seeded) -> None:
    await seeded.svc.create_project("Starrable")

    def flow(page: Any) -> None:
        page.goto(f"{seeded.base_url}/projects")
        star = page.locator("#list tr", has_text="Starrable").locator("[data-star]")
        star.wait_for()
        # The row is drawn again, but the sidebar's refresh is still on its way.
        page.evaluate(
            """() => { const go = NM.refreshNav; NM.refreshNav = () =>
              new Promise((ok) => { window.letGo = ok; }).then(() => { NM.refreshNav = go; }); }"""
        )
        star.click()
        expect(star).to_have_attribute("aria-pressed", "true")
        page.wait_for_function("() => !!window.letGo")
        star.click()
        page.evaluate("window.letGo()")
        expect(page.locator(".toast.show", has_text="Unstarred: Starrable")).to_be_visible()
        expect(star).to_have_attribute("aria-pressed", "false")

    await _browse(flow)


async def test_a_late_rename_leaves_the_next_dialog_open(seeded: Seeded) -> None:
    await seeded.svc.create_project("Slow")

    def flow(page: Any) -> None:
        page.goto(f"{seeded.base_url}/projects")
        page.get_by_role("button", name="Actions for Slow").click()
        page.get_by_role("menuitem", name="Rename…").click()
        dialog = page.locator("#manage-dialog")
        dialog.get_by_label("Name").fill("Renamed")
        held = _hold(page, "**/api/v1/projects/*", "PATCH")
        dialog.get_by_role("button", name="Save").click()
        rename = _wait_held(page, held)
        dialog.get_by_role("button", name="Cancel").click()
        expect(dialog).to_be_hidden()
        page.get_by_role("button", name="New project").first.click()
        dialog.get_by_label("Name").fill("Half typed")
        expect(dialog.get_by_role("button", name="Create")).to_be_enabled()
        rename.continue_()
        expect(page.locator(".toast.show", has_text="Renamed to Renamed")).to_be_visible()
        expect(dialog).to_be_visible()
        expect(dialog.get_by_label("Name")).to_have_value("Half typed")

    await _browse(flow)


async def test_a_move_names_the_project_it_went_into(seeded: Seeded) -> None:
    for name in ("Alpha", "Beta", "Mover"):
        await seeded.svc.create_project(name)

    def flow(page: Any) -> None:
        page.goto(f"{seeded.base_url}/projects")
        page.get_by_role("button", name="Actions for Mover").click()
        page.get_by_role("menuitem", name="Move").click()
        into = page.locator("#pm-parent")
        into.select_option(label="Alpha")
        held = _hold(page, "**/api/v1/projects/*", "PATCH")
        page.locator("#pm-go").click()
        move = _wait_held(page, held)
        into.select_option(label="Beta")
        move.continue_()
        expect(page.locator(".toast.show", has_text="Moved into Alpha")).to_be_visible()

    await _browse(flow)


async def test_what_you_type_while_a_form_saves_stays_unsaved(unlocked: Server) -> None:
    def flow(page: Any) -> None:
        _sign_in(page, unlocked, "agents")
        form = page.locator("#agent-limits-form")
        box = form.get_by_label("Conversations at once")
        held = _hold(page, "**/api/v1/agents/limits", "PATCH")
        box.fill("5")
        form.get_by_role("button", name="Save").click()
        save = _wait_held(page, held)
        box.fill("7")
        save.continue_()
        expect(page.locator(".toast.show", has_text="Saved: 5 conversations")).to_be_visible()
        expect(form.get_by_role("button", name="Save")).to_be_enabled()
        expect(form.locator("[data-unsaved]")).to_have_text("Unsaved changes")
        form.get_by_role("button", name="Discard").click()
        expect(box).to_have_value("5")

    await _browse(flow)


async def test_a_kept_draft_never_brings_back_a_field_you_did_not_edit(unlocked: Server) -> None:
    def flow(page: Any) -> None:
        _sign_in(page, unlocked, "signin")
        form = page.locator("#access-form")
        form.locator("[name=ips]").evaluate(
            "(el) => { el.closest('details')?.setAttribute('open', ''); }"
        )
        form.locator("[name=ips]").fill("127.0.0.1")
        page.locator("#tab-appearance").click()
        expect(form).to_have_count(0)
        # Another tab of the browser, or another person, changes the other field meanwhile.
        page.evaluate(
            """() => NM.server.settings.saveSecurity({ allowed_origins: [location.origin, 'https://new.example'],
              allowed_ips: [], require_master_key_for_dashboard: false,
              trust_proxy_headers: false })"""
        )
        page.locator("#tab-signin").click()
        expect(form.locator("[name=ips]")).to_have_value("127.0.0.1")
        expect(form.locator("[name=origins]")).to_have_value(re.compile("https://new.example"))

    await _browse(flow)


async def test_back_to_list_keeps_the_grouping_you_just_chose(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="Open me", is_task=True)

    def flow(page: Any) -> str:
        page.goto(f"{seeded.base_url}/tasks")
        page.locator(".task[data-id]").first.wait_for()
        open_display(page).locator("[data-g=status]").click()
        return str(page.evaluate("JSON.parse(sessionStorage.getItem('nm-list')).url"))

    assert "group=status" in await _browse(flow)


async def test_upcoming_shows_a_remembered_view_in_its_address(seeded: Seeded) -> None:
    def flow(page: Any) -> str:
        page.goto(f"{seeded.base_url}/upcoming?view=month")
        page.evaluate("localStorage.setItem('nm-upcoming-view', 'month')")
        page.goto(f"{seeded.base_url}/upcoming")
        page.locator(".cal-grid").wait_for()
        return str(page.url)

    assert (await _browse(flow)).endswith("/upcoming?view=month")
