# ruff: noqa: E501, F811
"""A slow, older answer must never be drawn over a newer one (frontend review 3.3).

The first request to the page's data endpoint is held back after its (old) answer is captured; the data
then changes, a refresh makes a second request that is answered at once, and only then is the old answer
released. The page must still show the new data.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_connect_wizard import locked  # noqa: E402, F401
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


async def _add_inbox_task(svc: Any) -> None:
    await svc.add_item(title="Late arrival", is_task=True)


async def _add_project(svc: Any) -> None:
    await svc.create_project("Late project")


async def _add_tag(svc: Any) -> None:
    await svc.add_item(title="Tagged late", is_task=True, tags=["latetag"])


async def _add_activity(svc: Any) -> None:
    await svc.add_item(title="Late activity item", is_task=True)


async def _add_tree_item(svc: Any) -> None:
    project = await svc.create_project("Late tree project")
    item = await svc.add_item(title="Late tree task", is_task=True)
    await svc.set_project(item.id, project.id)


async def _add_dependency(svc: Any) -> None:
    blocker = await svc.add_item(title="Late blocker", is_task=True)
    blocked = await svc.add_item(title="Late blocked", is_task=True)
    await svc.add_dependency(blocker.id, blocked.id)


async def _register_agent(svc: Any) -> None:
    from notesmcp.agents import messaging

    await messaging.register(svc.cache, prefix="nmcp_late", display_name="Late Agent")


async def _add_created(svc: Any) -> None:
    for n in range(3):
        await svc.add_item(title=f"Created late {n}", is_task=True)


CASES: dict[str, tuple[str, str, Callable[[Any], Awaitable[None]], str]] = {
    "inbox": ("/inbox", "**/queries/find-items?*no_project=true*", _add_inbox_task, "Late arrival"),
    "projects": ("/projects", "**/api/v1/tasks/by-project", _add_project, "Late project"),
    "tags": ("/tags", "**/queries/summarize*", _add_tag, "latetag"),
    "activity": ("/activity", "**/api/v1/changes?*days=30*", _add_activity, "Late activity item"),
    "tree": ("/tree", "**/api/ui/tree*", _add_tree_item, "Late tree task"),
    "map": ("/map", "**/api/ui/map*", _add_dependency, "Late blocker"),
    "insights": ("/insights", "**/queries/stats*", _add_created, ""),
    "agents": ("/agents", "**/agents/list*", _register_agent, "Late Agent"),
    "welcome": ("/welcome", "**/agents/connected-keys*", _add_created, ""),
}


def _stale_answer(seeded: Seeded, loop: asyncio.AbstractEventLoop, name: str) -> dict[str, Any]:
    path, glob, mutate, expected = CASES[name]
    held: dict[str, Any] = {"calls": 0}

    def handler(route: Any) -> None:
        held["calls"] += 1
        if held["calls"] == 1:
            held["route"], held["old"] = route, route.fetch()  # the old data, answered later
        else:
            route.continue_()

    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route(glob, handler)
        page.goto(seeded.base_url + path)
        page.wait_for_timeout(600)
        first_text = page.inner_text("#main")
        asyncio.run_coroutine_threadsafe(mutate(seeded.svc), loop).result(timeout=10)
        page.evaluate("NM.live.refreshAll()")
        try:
            if expected:
                page.wait_for_function(
                    "(t) => document.getElementById('main').innerText.includes(t)",
                    arg=expected,
                    timeout=6000,
                )
            else:
                page.wait_for_timeout(1500)
            first_saw_new = True
        except sync_api.TimeoutError:
            first_saw_new = False
        page.wait_for_timeout(600)
        before = page.inner_text("#main")
        if "route" in held:
            held["route"].fulfill(response=held["old"])
        page.wait_for_timeout(1200)
        after = page.inner_text("#main")
        out = {
            "calls": held["calls"],
            "new_drawn": first_saw_new and first_text != before,
            "unchanged_after_old": before == after,
        }
        if before != after:
            old_lines, new_lines = before.splitlines(), after.splitlines()
            out["diff"] = [(a, b) for a, b in zip(old_lines, new_lines, strict=False) if a != b][:4]
        browser.close()
    return out


@pytest.mark.parametrize("name", list(CASES))
async def test_a_slow_old_answer_does_not_overwrite_a_newer_one(seeded: Seeded, name: str) -> None:
    loop = asyncio.get_running_loop()
    out = await asyncio.to_thread(_in_browser_thread, lambda: _stale_answer(seeded, loop, name))
    assert out["calls"] >= 2 and out["new_drawn"], out
    assert out["unchanged_after_old"], out


def _settings_tab_switch(server: Any) -> dict[str, Any]:
    """Open API keys, hold its answer back, move to the Data tab, then release the keys answer."""
    from tests.e2e.test_connect_wizard import _sign_in

    held: dict[str, Any] = {"calls": 0}

    def handler(route: Any) -> None:
        held["calls"] += 1
        if held["calls"] == 1:
            held["route"], held["old"] = route, route.fetch()
        else:
            route.continue_()

    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        page.wait_for_timeout(800)
        page.route("**/api/v1/settings/api-keys?*", handler)
        page.goto(server.base_url + "/settings?tab=keys")
        page.wait_for_timeout(600)
        page.locator("#tab-data").click()
        page.wait_for_function(
            "() => document.getElementById('pane').innerText.includes('Export')", timeout=8000
        )
        before = page.inner_text("#pane")
        if "route" in held:
            held["route"].fulfill(response=held["old"])
        page.wait_for_timeout(1200)
        after = page.inner_text("#pane")
        out = {
            "held": "route" in held,
            "data_drawn": "Export" in before,
            "unchanged_after_old": before == after,
        }
        if before != after:
            out["after"] = after[:160]
        browser.close()
    return out


async def test_a_slow_answer_for_the_previous_settings_tab_does_not_overwrite_the_new_tab(
    locked: Any,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _settings_tab_switch(locked))
    assert out["held"] and out["data_drawn"], out
    assert out["unchanged_after_old"], out


def _search_twice(seeded: Seeded) -> dict[str, Any]:
    """Search "alpha" (answer held back), then "beta" (answered at once), then release the alpha answer."""
    held: dict[str, Any] = {"calls": 0}

    def handler(route: Any) -> None:
        held["calls"] += 1
        if held["calls"] == 1:
            held["route"], held["old"] = route, route.fetch()
        else:
            route.continue_()

    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route("**/api/v1/queries/find-items*", handler)
        page.goto(seeded.base_url + "/search?q=alpha")
        page.wait_for_timeout(600)
        page.fill("#q", "beta")
        page.keyboard.press("Enter")
        page.wait_for_function(
            "() => document.getElementById('main').innerText.includes('beta note')", timeout=6000
        )
        before = page.inner_text("#main")
        if "route" in held:
            held["route"].fulfill(response=held["old"])
        page.wait_for_timeout(1200)
        after = page.inner_text("#main")
        out = {
            "calls": held["calls"],
            "box": page.input_value("#q"),
            "unchanged_after_old": before == after,
        }
        out["shows_alpha"] = "alpha note" in after
        browser.close()
    return out


async def test_a_slow_earlier_search_does_not_overwrite_the_newer_one(seeded: Seeded) -> None:
    await seeded.svc.add_item(title="alpha note", is_task=False, body="first word")
    await seeded.svc.add_item(title="beta note", is_task=False, body="second word")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _search_twice(seeded))
    assert out["calls"] >= 2 and out["box"] == "beta", out
    assert out["unchanged_after_old"] and not out["shows_alpha"], out
