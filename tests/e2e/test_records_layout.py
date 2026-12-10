# ruff: noqa: F811, E501
"""How a type's values sit in the table, the board and the record page: whole and lined up."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_types, records
from tests.e2e.test_records_ui import World, _browse, world  # noqa: F401

pytestmark = pytest.mark.e2e

_DEAL = RecordTypeDef(
    name="Deal",
    purpose="Sales deals",
    fields=(
        FieldDef("title", FieldKind.TEXT, required=True),
        FieldDef("company", FieldKind.TEXT),
        FieldDef("stage", FieldKind.ENUM, options=("Lead", "Won")),
        FieldDef("amount", FieldKind.MONEY, currency="EUR"),
        FieldDef("close_date", FieldKind.DATE),
        FieldDef("next_call", FieldKind.DATETIME),
        FieldDef("seats", FieldKind.NUMBER),
        FieldDef("share", FieldKind.PERCENT),
        FieldDef("notes", FieldKind.TEXT, long=True),
        FieldDef("contact", FieldKind.EMAIL),
        FieldDef("site", FieldKind.URL),
    ),
    summary_fields=("title", "company", "amount", "close_date"),
    mode="report",
)
_COLS = "title,company,stage,amount,close_date,next_call,seats,share,notes,contact,site"
_NOTE = "Renewal talks with procurement, legal and the platform team about seats and pricing tiers."


async def _seed_deals(world: World) -> str:
    await record_types.define_type(world.svc, world.project, _DEAL, author="seed")
    first = ""
    for index, amount in enumerate(("98746.27", "778072.35", "5.10")):
        made = await records.write_record(
            world.svc,
            world.project,
            "Deal",
            {
                "title": f"Deal {index:02d} platform renewal",
                "company": "Northwind Traders International",
                "stage": "Lead",
                "amount": {"amount": amount, "currency": "EUR"},
                "close_date": "2027-01-10",
                "next_call": "2027-01-12T15:30:00+00:00",
                "seats": 1200 + index * 7,
                "share": 0.125 + index,
                "notes": _NOTE,
                "contact": "buyer@northwind.example.com",
                "site": "https://northwind.example.com/deals/renewal",
            },
            author="seed",
        )
        first = first or str(made.record["id"])
    return first


# The lines a cell's text is drawn on: one top per line of its text (not of the boxes around it).
_LINES = """(el) => { const tops = new Set(), walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) { const r = document.createRange(); r.selectNodeContents(n);
    for (const x of r.getClientRects()) if (x.width > 0) tops.add(Math.round(x.bottom)); }
  return tops.size; }"""


def _short_values(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        page.goto(f"{world.base_url}/records/{world.project}/Deal?cols={_COLS}")
        page.wait_for_selector("#records-body tbody tr")
        out: dict[str, Any] = {}
        for i, name in enumerate(_COLS.split(","), start=2):
            if name in ("close_date", "next_call", "amount", "seats", "share"):
                out[name] = page.locator(f"#records-body tbody td:nth-child({i})").evaluate_all(
                    f"tds => tds.map({_LINES})"
                )
                out[name + "_head"] = page.locator(
                    f"#records-body thead th:nth-child({i})"
                ).evaluate(_LINES)
        return out

    return _browse(world, go)


async def test_dates_amounts_and_numbers_never_break_inside_a_value(world: World) -> None:
    await _seed_deals(world)
    out = await asyncio.to_thread(_short_values, world)
    assert {k: v for k, v in out.items() if v not in (1, [1, 1, 1])} == {}


def _phone_overflow(world: World) -> int:
    def go(page: Any) -> int:
        page.set_viewport_size({"width": 320, "height": 800})
        page.goto(f"{world.base_url}/records/{world.project}/Deal?cols={_COLS}")
        page.wait_for_selector("#records-body tbody tr")
        return int(page.evaluate("document.documentElement.scrollWidth - window.innerWidth"))

    return _browse(world, go)


async def test_values_kept_whole_still_fit_a_small_phone(world: World) -> None:
    await _seed_deals(world)
    assert await asyncio.to_thread(_phone_overflow, world) <= 0


_TABULAR = "(el) => getComputedStyle(el).fontVariantNumeric.includes('tabular-nums')"
# Where each cell's text ends: a right-aligned column ends every value at the same x.
_TEXT_RIGHT = """(tds) => tds.map((td) => { const r = document.createRange(); r.selectNodeContents(td);
  return Math.round(Math.max(...[...r.getClientRects()].map((x) => x.right))); })"""


def _number_columns(world: World, record: str) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Deal?cols={_COLS}")
        page.wait_for_selector("#records-body tbody tr")
        for i, name in enumerate(_COLS.split(","), start=2):
            if name in ("amount", "seats", "share"):
                cells = page.locator(f"#records-body tbody td:nth-child({i})")
                head = page.locator(f"#records-body thead th:nth-child({i})")
                out[name] = {
                    "ends": len(set(cells.evaluate_all(_TEXT_RIGHT))),
                    "tabular": all(cells.evaluate_all(f"tds => tds.map({_TABULAR})")),
                    "head_align": head.evaluate("(th) => getComputedStyle(th).textAlign"),
                }
        page.goto(f"{world.base_url}/records/{world.project}/Deal?layout=board&by=stage")
        # The element that draws the figures: the innermost one holding the amount.
        figures = "(el) => [...el.querySelectorAll('*')].filter((x) => x.textContent.includes('€')).pop() || el"
        amount = page.locator("#records-body .meta", has_text="Amount:").first
        amount.wait_for()
        out["board_tabular"] = amount.evaluate(f"(el) => ({_TABULAR})(({figures})(el))")
        page.goto(f"{world.base_url}/record/{record}")
        value = page.locator('[data-field="amount"] td')
        value.wait_for()
        out["record_tabular"] = value.evaluate(f"(el) => ({_TABULAR})(({figures})(el))")
        return out

    return _browse(world, go)


async def test_amounts_and_numbers_line_up_in_tabular_figures(world: World) -> None:
    record = await _seed_deals(world)
    out = await asyncio.to_thread(_number_columns, world, record)
    for name in ("amount", "seats", "share"):
        assert out[name] == {"ends": 1, "tabular": True, "head_align": "right"}, (name, out)
    assert out["board_tabular"] and out["record_tabular"], out
