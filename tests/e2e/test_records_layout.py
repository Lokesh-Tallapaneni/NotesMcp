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
        FieldDef("proposal_url", FieldKind.URL),
        FieldDef("partners", FieldKind.LIST, item=FieldDef("item", FieldKind.TEXT)),
    ),
    summary_fields=("title", "company", "amount", "close_date"),
    mode="report",
)
_COLS = "title,company,stage,amount,close_date,next_call,seats,share,notes,contact,proposal_url"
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
                "proposal_url": "https://northwind.example.com/deals/renewal",
                "partners": ["Contoso", "Fabrikam"],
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


def _new_record_form(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.set_viewport_size({"width": 1440, "height": 700})
        page.goto(f"{world.base_url}/records/{world.project}/Deal")
        page.wait_for_selector("#records-body tbody tr")
        page.locator("#rec-new").click()
        form = page.locator("#record-form")
        form.wait_for()
        out["notes_h"] = form.locator('[name="notes"]').evaluate("(el) => el.offsetHeight")
        out["line_h"] = form.locator('[name="company"]').evaluate("(el) => el.offsetHeight")
        out["narrow"] = form.locator(
            "input.field:not([name$='#currency']), select.field, textarea.field"
        ).evaluate_all(
            """(els) => { const w = document.getElementById('record-form').clientWidth;
              return els.filter((e) => e.offsetWidth < w * 0.6).map((e) => e.name); }"""
        )
        out["placeholders"] = form.locator("[placeholder]").evaluate_all(
            "(els) => Object.fromEntries(els.map((e) => [e.name, e.placeholder]))"
        )
        save = page.locator("#record-save")
        out["save_in_view"] = save.evaluate(
            """(b) => { const r = b.getBoundingClientRect(), d = document.getElementById('record-dialog').getBoundingClientRect();
              return r.bottom <= Math.min(d.bottom, innerHeight) + 1 && r.top >= d.top; }"""
        )
        save.click()
        page.wait_for_function(
            "() => document.activeElement && document.activeElement.name === 'title'"
        )
        out["focused"] = page.evaluate("document.activeElement.name")
        out["invalid"] = form.locator('[name="title"]').get_attribute("aria-invalid")
        # After the errors are shown, the example under the datetime field is still tied to it.
        out["help"] = form.locator('[name="next_call"]').get_attribute("aria-describedby")
        return out

    return _browse(world, go)


async def test_the_record_form_has_room_to_type_and_shows_no_example_as_a_value(
    world: World,
) -> None:
    await _seed_deals(world)
    out = await asyncio.to_thread(_new_record_form, world)
    assert out["notes_h"] >= 3 * out["line_h"] - 16, out
    assert out["narrow"] == [], out
    assert out["save_in_view"] and out["focused"] == "title" and out["invalid"] == "true", out
    # An example that reads as data ("12.50", "https://", "name@example.com") is never a placeholder.
    looks_like_data = {
        name: text
        for name, text in out["placeholders"].items()
        if any(ch.isdigit() for ch in text) or "@" in text or "://" in text
    }
    assert looks_like_data == {}, out["placeholders"]
    assert out["help"] == "f-next_call-help", out


def _schema_and_record_details(world: World, record: str) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(f"{world.base_url}/records/{world.project}/Deal/schema")
        page.wait_for_selector("#schema-fields [data-field-row]")
        # Each row's cells end on one line, so the row rules are unbroken.
        out["row_bottoms"] = page.locator("#schema-fields tr").evaluate_all(
            "(trs) => trs.map((tr) => new Set([...tr.cells].map((td) => Math.round(td.getBoundingClientRect().bottom))).size)"
        )
        page.locator('#schema-fields tr:nth-child(7) [name="name"]').fill("licences")
        page.locator("#schema-add-field").click()
        out["removes"] = page.locator("[data-remove-field]").evaluate_all(
            "(bs) => bs.map((b) => b.getAttribute('aria-label'))"
        )
        table = f"{world.base_url}/records/{world.project}/Deal"
        page.goto(table + "?sort=title:desc")
        page.wait_for_selector("#records-body tbody tr")
        title = page.locator("#records-body tbody td:nth-child(2) a").first
        out["title_line"] = title.evaluate("(a) => getComputedStyle(a).textDecorationLine")
        page.locator("#rec-display").click()
        page.locator("#rec-save-view").click()
        page.locator("#vd-name").fill("Newest first")
        page.locator("#vd-save").click()
        out["toast"] = page.locator(".toast.show", has_text="Newest first").inner_text()
        title.click()
        page.wait_for_selector('[data-field="partners"]')
        out["labels"] = page.locator("#records-body th[scope=row]").evaluate_all(
            f"(ths) => ths.filter((th) => ({_LINES})(th) > 1).map((th) => th.textContent)"
        )
        out["list_pills"] = page.locator('[data-field="partners"] .chip').count()
        out["partners"] = page.locator('[data-field="partners"] td').inner_text()
        back = page.get_by_role("link", name="Back to list")
        back.wait_for()
        out["back_hit"] = back.evaluate(
            "(a) => Math.max(a.getBoundingClientRect().height, parseFloat(getComputedStyle(a, '::before').height) || 0)"
        )
        return out

    return _browse(world, go)


async def test_schema_rows_and_record_details_read_cleanly(world: World) -> None:
    record = await _seed_deals(world)
    out = await asyncio.to_thread(_schema_and_record_details, world, record)
    assert set(out["row_bottoms"]) == {1}, out
    removes = out["removes"]
    assert len(set(removes)) == len(removes), removes
    assert "Remove field licences" in removes and "Remove field seats" not in removes, removes
    assert out["title_line"] == "none", out
    assert out["toast"].startswith("Saved view: Newest first"), out
    assert out["labels"] == [], out
    assert out["list_pills"] == 0 and "Contoso" in out["partners"], out
    assert out["back_hit"] >= 24, out
