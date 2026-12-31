# ruff: noqa: E501, F811
"""A page that is left frees its live stream: frozen pages held six sockets and every new page waited behind them."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e

SPY = """
window.__streams = [];
const Real = window.EventSource;
window.EventSource = function (url) {
  const es = new Real(url); const rec = { url, closed: false };
  const close = es.close.bind(es); es.close = () => { rec.closed = true; close(); };
  window.__streams.push(rec); return es;
};
window.EventSource.prototype = Real.prototype;
"""
STATE = "() => ({ opened: window.__streams.length, open: window.__streams.filter(s => !s.closed).length })"
LEADER_HELD = (
    "async () => (await navigator.locks.query()).held.some(l => l.name === 'nm-live-leader')"
)


def _leave_and_return(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context().new_page()
        page.add_init_script(SPY)
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_function("() => window.__streams.length === 1")
        out: dict[str, Any] = {
            "before": page.evaluate(STATE),
            "leader_before": page.evaluate(LEADER_HELD),
        }
        page.evaluate(
            "window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))"
        )
        page.wait_for_timeout(200)
        out["left"] = page.evaluate(STATE)
        out["leader_left"] = page.evaluate(LEADER_HELD)
        page.evaluate(
            "window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))"
        )
        page.wait_for_function("() => window.__streams.length === 2")
        out["back"] = page.evaluate(STATE)
        out["leader_back"] = page.evaluate(LEADER_HELD)
        browser.close()
    return out


async def test_leaving_closes_the_stream_and_frees_the_lock_and_returning_reopens_it(
    seeded: Seeded,
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _leave_and_return(seeded))
    assert out["before"] == {"opened": 1, "open": 1} and out["leader_before"] is True, out
    assert out["left"] == {"opened": 1, "open": 0} and out["leader_left"] is False, out
    assert out["back"] == {"opened": 2, "open": 1} and out["leader_back"] is True, out


def _left_while_waiting(seeded: Seeded) -> dict[str, Any]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        ctx = browser.new_context()
        first, second = ctx.new_page(), ctx.new_page()
        for p in (first, second):
            p.add_init_script(SPY)
        first.goto(f"{seeded.base_url}/today")
        first.wait_for_function("() => window.__streams.length === 1")
        second.goto(f"{seeded.base_url}/inbox")
        second.wait_for_timeout(300)
        waiting = second.evaluate(STATE)
        second.evaluate(
            "window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))"
        )
        first.evaluate(
            "window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))"
        )
        second.wait_for_timeout(600)
        out = {"waiting": waiting, "after": second.evaluate(STATE), "first": first.evaluate(STATE)}
        browser.close()
    return out


async def test_a_page_left_while_waiting_for_the_lock_never_opens_a_stream(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _left_while_waiting(seeded))
    assert out["waiting"]["opened"] == 0, out
    assert out["after"]["opened"] == 0, out
    assert out["first"]["open"] == 0, out
