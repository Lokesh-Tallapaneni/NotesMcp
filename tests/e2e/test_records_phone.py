# ruff: noqa: F811
"""The record pages fit a phone: nothing makes the page scroll sideways at 390 px."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from tests.e2e.test_records_ui import World, _browse, world  # noqa: F401

pytestmark = pytest.mark.e2e


def _phone_width(world: World) -> dict[str, int]:
    def go(page: Any) -> dict[str, int]:
        page.set_viewport_size({"width": 390, "height": 800})
        wide: dict[str, int] = {}
        paths = [
            "/records",
            f"/records/{world.project}/Job",
            f"/records/{world.project}/Job/schema",
            f"/record/{world.ids['job']}",
        ]
        for path in paths:
            page.goto(f"{world.base_url}{path}")
            page.wait_for_selector("#records-body table, #records-body .empty, #schema-form")
            wide[path] = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        return wide

    return _browse(world, go)


async def test_the_record_pages_do_not_scroll_sideways_on_a_phone(world: World) -> None:
    overflow = await asyncio.to_thread(_phone_width, world)
    assert {path: px for path, px in overflow.items() if px > 0} == {}


# Schema editor controls that end past the screen edge or are drawn 0 px wide. The panel clips its
# overflow, so the page itself never scrolls sideways even when a control is cut off.
_CUT_OFF_CONTROLS = """() => [...document.querySelectorAll(
    '#schema-form input, #schema-form select, #schema-form button')]
  .filter((el) => el.offsetParent !== null)
  .map((el) => [el.getAttribute('name') || el.id || el.textContent.trim(),
                el.getBoundingClientRect()])
  .filter(([, r]) => r.right > window.innerWidth || r.width < 1)
  .map(([name]) => name)"""


def _schema_on_a_phone(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        page.set_viewport_size({"width": 390, "height": 800})
        page.goto(f"{world.base_url}/records/{world.project}/Job/schema")
        page.wait_for_selector("#schema-fields [data-field-row]")
        return {
            "cut_off": page.evaluate(_CUT_OFF_CONTROLS),
            "header_shown": page.is_visible("table.schema-grid thead"),
            "required_said": page.is_visible("[data-field-row] .cell-label"),
        }

    return _browse(world, go)


async def test_every_schema_control_fits_on_a_phone(world: World) -> None:
    seen = await asyncio.to_thread(_schema_on_a_phone, world)
    assert seen["cut_off"] == []
    # No table header on a phone (UI rule), so each card says what its checkbox means.
    assert not seen["header_shown"] and seen["required_said"]


_LABEL_GAPS = """() => [...document.querySelectorAll('#schema-form label.meta[for]')]
  .map((label) => {
    const below = document.getElementById(label.htmlFor).getBoundingClientRect().top;
    return [label.textContent, Math.round(below - label.getBoundingClientRect().bottom)];
  })"""


def _schema_labels(world: World) -> dict[int, list[list[Any]]]:
    def go(page: Any) -> dict[int, list[list[Any]]]:
        seen: dict[int, list[list[Any]]] = {}
        for width in (390, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            page.goto(f"{world.base_url}/records/{world.project}/Job/schema")
            page.wait_for_selector("#schema-fields [data-field-row]")
            seen[width] = page.evaluate(_LABEL_GAPS)
        return seen

    return _browse(world, go)


async def test_schema_labels_sit_above_their_inputs_with_a_gap(world: World) -> None:
    seen = await asyncio.to_thread(_schema_labels, world)
    for width, gaps in seen.items():
        assert gaps and all(gap >= 4 for _, gap in gaps), (width, gaps)


def _select_looks(world: World) -> dict[str, str]:
    def go(page: Any) -> dict[str, str]:
        page.goto(f"{world.base_url}/records/{world.project}/Job/schema")
        page.wait_for_selector("#schema-mode")
        return dict(
            page.evaluate(
                "() => Object.fromEntries([...document.querySelectorAll('select')].map("
                "(s) => [s.getAttribute('name') || s.id, getComputedStyle(s).appearance]))"
            )
        )

    return _browse(world, go)


async def test_no_select_falls_back_to_the_os_control(world: World) -> None:
    looks = await asyncio.to_thread(_select_looks, world)
    drawn = ("none", "base-select")
    assert looks and {name: a for name, a in looks.items() if a not in drawn} == {}
