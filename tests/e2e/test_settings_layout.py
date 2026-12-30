# ruff: noqa: E501
"""Settings sections are a left nav on wide screens and stay usable on narrow ones."""

from __future__ import annotations

import asyncio

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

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
            assert first and second
            pane = page.locator("#pane").bounding_box()
            out[name] = {
                "stacked": second["y"] > first["y"] + first["height"] - 2
                and abs(second["x"] - first["x"]) < 2,
                "pane_shown": page.locator("#pane").is_visible(),
                "pane_right": bool(pane and pane["x"] > first["x"] + first["width"] - 2),
                "no_overflow": bool(
                    page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                ),
            }
        browser.close()
    return out


async def test_settings_sections_stand_beside_the_page_when_wide_and_alone_when_narrow(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _layout(locked))
    beside = {"stacked": True, "pane_shown": True, "pane_right": True, "no_overflow": True}
    assert out["wide"] == beside
    assert out["narrow"] == {**beside, "pane_shown": False, "pane_right": False}


def _live_keys(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    mint = """async (label) => {
      const csrf = document.querySelector('meta[name="csrf"]').content;
      const r = await fetch('/api/v1/api-keys', { method: 'POST',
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
        page.get_by_role("button", name="New key").wait_for()
        out["minted_elsewhere"] = page.evaluate(mint, "made-elsewhere")
        page.evaluate("document.dispatchEvent(new CustomEvent('nm:changed'))")
        page.locator("tr", has_text="made-elsewhere").wait_for()
        out["appeared_without_reload"] = True
        page.get_by_role("button", name="New key").click()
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
        page.get_by_role("button", name="New key").click()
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
        out["row_kind"] = row.locator("td").nth(1).inner_text()
        out["api_kind"] = page.evaluate(
            "fetch('/api/v1/api-keys').then(r => r.json())"
            ".then(d => d.items.find(k => k.label === 'my-phone').kind)"
        )
        browser.close()
    return out


async def test_the_keys_tab_mints_a_person_key_from_the_kind_choice(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _kind_selector(locked))
    assert out["choices"] == [
        "An AI tool\nClaude or another agent. Its changes are applied and shown for you to Keep or Revert.",
        "An app I use myself\nLike your phone. Its changes apply directly and count as yours.",
    ]
    assert out["default"] == "agent" and float(str(out["smallest_px"])) >= 12
    assert str(out["row_kind"]).endswith("Your app") and out["api_kind"] == "person"


def _data_pane(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        # The tabs are in the page before the script that answers a click on them.
        page.locator("#tabs [aria-selected=true]").wait_for()
        page.get_by_role("tab", name="Data").click()
        link = page.locator("#export-link")
        link.wait_for()
        out["href"] = link.get_attribute("href")
        out["retention_shown"] = page.locator("#server-config dt", has_text="Archive").count() == 1
        out["config_terms"] = page.locator("#server-config dt").all_inner_texts()
        out["headings"] = page.locator("#pane h3").all_inner_texts()
        out["export_lede_words"] = len(page.locator("#export-lede").inner_text().split())
        more = page.locator("#pane details", has_text="What is included")
        out["detail_folded"] = more.get_attribute("open") is None
        more.locator("summary").click()
        out["detail_names_backup"] = "notesmcp --backup FILE" in more.inner_text()
        with page.expect_download() as dl:
            link.click()
        out["filename"] = dl.value.suggested_filename
        browser.close()
    return out


async def test_the_data_tab_offers_a_json_export_download(locked: Server) -> None:  # noqa: F811
    out = await asyncio.to_thread(_in_browser_thread, lambda: _data_pane(locked))
    assert out["href"] == "/api/v1/export" and out["retention_shown"] is True
    # One sentence on Export, the detail folded; the read-only settings in one list.
    assert out["export_lede_words"] <= 15 and out["detail_folded"] is True, out
    assert out["detail_names_backup"] is True, out
    assert out["config_terms"] == ["Time zone", "Database", "Archive"], out
    assert out["headings"][0] == "This server", out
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


def _keys_first(server: Server) -> dict[str, object]:
    out: dict[str, object] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{server.base_url}/settings/login?next=/settings?tab=keys")
        page.fill("input[name=passphrase]", PASSPHRASE)
        page.keyboard.press("Enter")
        new = page.get_by_role("button", name="New key")
        new.wait_for()
        out["pane_heading"] = page.locator("#pane h2").first.inner_text()
        out["form_before"] = page.locator("#mint-form").count()
        out["empty"] = page.locator("#pane .empty").inner_text()
        new.click()
        dialog = page.get_by_role("dialog", name="New key")
        expect(dialog).to_be_visible()
        out["order"] = dialog.locator(
            "form > fieldset > legend, form label > span.u-weight-500, form > details > summary"
        ).evaluate_all("(els) => els.map((e) => e.textContent.trim())")
        out["focused"] = page.evaluate("document.activeElement.name")
        out["limits_open"] = dialog.locator("details[data-limits-more]").get_attribute("open")
        # Everything cannot be limited, so the limits fold away for it as for an app key.
        dialog.get_by_label("Everything").check()
        out["limits_hidden_for_everything"] = dialog.locator(
            "details[data-limits-more]"
        ).is_hidden()
        dialog.get_by_label("Read and change").check()
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        new.click()
        dialog.locator("input[name=label]").fill("laptop")
        dialog.get_by_role("button", name="Create key").click()
        expect(dialog).to_be_hidden()
        token = page.get_by_label("New API key")
        expect(token).to_be_visible()
        out["token_before_list"] = page.evaluate(
            "document.querySelector('#pane .key-token').compareDocumentPosition(document.querySelector('#pane table')) & Node.DOCUMENT_POSITION_FOLLOWING"
        )
        out["copy_focused"] = page.evaluate("document.activeElement.hasAttribute('data-key-copy')")
        browser.close()
    return out


async def test_the_keys_tab_lists_keys_first_and_creates_one_in_a_dialog(
    locked: Server,  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _keys_first(locked))
    assert out["pane_heading"] == "API keys" and out["form_before"] == 0, out
    assert "No keys yet" in str(out["empty"]), out
    assert out["order"] == [
        "Name",
        "Who uses it?",
        "What may it do?",
        "Limit to some projects or actions",
        "Expires",
    ], out
    assert out["focused"] == "label" and out["limits_open"] is None, out
    assert out["limits_hidden_for_everything"] is True, out
    assert out["token_before_list"] and out["copy_focused"] is True, out
