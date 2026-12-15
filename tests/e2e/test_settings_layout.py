# ruff: noqa: E501
"""Settings sections are a left nav on wide screens and stay usable on narrow ones."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_connect_wizard import PASSPHRASE, Server, locked  # noqa: E402,F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


def _layout(server: Server) -> dict[str, dict[str, bool]]:
    out: dict[str, dict[str, bool]] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for name, width in (("wide", 1280), ("narrow", 600)):
            page = browser.new_context(viewport={"width": width, "height": 900}).new_page()
            page.goto(f"{server.base_url}/settings/login?next=/settings")
            page.fill("input[name=passphrase]", PASSPHRASE)
            page.keyboard.press("Enter")
            tabs = page.locator("#tabs .tab")
            tabs.first.wait_for()
            first, second = tabs.nth(0).bounding_box(), tabs.nth(1).bounding_box()
            pane = page.locator("#pane").bounding_box()
            assert first and second and pane
            out[name] = {
                "stacked": second["y"] > first["y"] + first["height"] - 2
                and abs(second["x"] - first["x"]) < 2,
                "pane_right": pane["x"] > first["x"] + first["width"] - 2,
                "no_overflow": bool(
                    page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                ),
            }
        browser.close()
    return out


async def test_settings_nav_is_vertical_when_wide_and_horizontal_when_narrow(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _layout(locked))
    assert out["wide"] == {"stacked": True, "pane_right": True, "no_overflow": True}
    assert out["narrow"]["stacked"] is False and out["narrow"]["pane_right"] is False
    assert out["narrow"]["no_overflow"] is True


def _live_keys(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    mint = """async (label) => {
      const csrf = document.querySelector('meta[name="csrf"]').content;
      const r = await fetch('/api/v1/settings/api-keys', { method: 'POST',
        headers: { 'content-type': 'application/json', 'x-csrf-token': csrf,
                   'X-Requested-With': 'NotesMCP' },
        body: JSON.stringify({ label, scope: 'read', expires_days: null }) });
      return r.status;
    }"""
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=keys")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.locator("#mint-form").wait_for()
        out["minted_elsewhere"] = page.evaluate(mint, "made-elsewhere")
        page.evaluate("document.dispatchEvent(new CustomEvent('nm:changed'))")
        page.locator("tr", has_text="made-elsewhere").wait_for()
        out["appeared_without_reload"] = True
        page.fill("#mint-form input[name=label]", "half-typed")
        out["second"] = page.evaluate(mint, "second-key")
        page.evaluate("document.dispatchEvent(new CustomEvent('nm:changed'))")
        page.wait_for_timeout(800)
        out["typing_kept"] = page.input_value("#mint-form input[name=label]")
        out["second_hidden_while_typing"] = page.locator("tr", has_text="second-key").count() == 0
        browser.close()
    return out


async def test_settings_keys_refresh_live_but_never_over_what_you_are_typing(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _live_keys(locked))
    assert out["minted_elsewhere"] == 201 and out["appeared_without_reload"] is True
    assert out["typing_kept"] == "half-typed" and out["second_hidden_while_typing"] is True


def _kind_selector(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=keys")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        kind = page.locator("#mint-kind")
        kind.wait_for()
        out["choices"] = kind.locator("label").all_inner_texts()
        out["default"] = page.locator("#mint-kind input:checked").get_attribute("value")
        out["smallest_px"] = page.evaluate(
            "Math.min(...[...document.querySelectorAll('#mint-kind, #mint-kind *')]"
            ".map(e => parseFloat(getComputedStyle(e).fontSize)))"
        )
        page.get_by_label("An app I use myself", exact=False).check()
        page.fill("#mint-form input[name=label]", "my-phone")
        page.get_by_role("button", name="Create key").click()
        row = page.locator("tr", has_text="my-phone")
        row.wait_for()
        out["row_kind"] = row.locator("td").nth(2).inner_text()
        out["api_kind"] = page.evaluate(
            "fetch('/api/v1/settings/api-keys').then(r => r.json())"
            ".then(d => d.items.find(k => k.label === 'my-phone').kind)"
        )
        browser.close()
    return out


async def test_the_keys_tab_mints_a_person_key_from_the_kind_choice(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _kind_selector(locked))
    assert out["choices"] == [
        "An AI tool\nClaude or another agent. Its changes are applied and shown for you to Keep or Undo.",
        "An app I use myself\nLike your phone. Its changes apply directly and count as yours.",
    ]
    assert out["default"] == "agent" and float(str(out["smallest_px"])) >= 12
    assert out["row_kind"] == "Person app" and out["api_kind"] == "person"


def _data_pane(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        page.get_by_role("tab", name="Data").click()
        link = page.locator("#export-link")
        link.wait_for()
        out["href"] = link.get_attribute("href")
        out["retention_shown"] = page.get_by_role("heading", name="Retention").count() == 1
        with page.expect_download() as dl:
            link.click()
        out["filename"] = dl.value.suggested_filename
        browser.close()
    return out


async def test_the_data_tab_offers_a_json_export_download(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _data_pane(locked))
    assert out["href"] == "/api/v1/export" and out["retention_shown"] is True
    assert str(out["filename"]).startswith("notesmcp-export-") and str(out["filename"]).endswith(
        ".json"
    )


def _login_page_audit(server: Server) -> dict[str, object]:
    from tests.e2e.test_ui_audit import ALLOWED_FAMILIES, ALLOWED_SIZES, TYPE_JS

    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        for name, width in (("phone", 390), ("desktop", 1280)):
            for scheme in ("light", "dark"):
                page = browser.new_context(
                    viewport={"width": width, "height": 800}, color_scheme=scheme
                ).new_page()
                page.goto(f"{server.base_url}/settings/login")
                page.get_by_label("Master key", exact=True).wait_for()
                found = page.evaluate(TYPE_JS)
                bad_sizes = [s for s in found["sizes"] if float(s) not in ALLOWED_SIZES]
                bad_fonts = [f for f in found["families"] if f not in ALLOWED_FAMILIES]
                out[f"{name}-{scheme}"] = {
                    "sizes_ok": not bad_sizes,
                    "fonts_ok": not bad_fonts,
                    "no_transform": not found["transforms"],
                    "fits": bool(
                        page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    ),
                    "labelled": page.get_by_label("Master key", exact=True).count() == 1,
                }
        browser.close()
    return out


async def test_the_login_page_follows_the_typography_spec_and_fits_every_viewport(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _login_page_audit(locked))
    expected = dict.fromkeys(("sizes_ok", "fonts_ok", "no_transform", "fits", "labelled"), True)
    assert out == {f"{w}-{s}": expected for w in ("phone", "desktop") for s in ("light", "dark")}
