# ruff: noqa: E501
"""Records in a browser: overview, a type's table and search, the form, a record page, the schema editor."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any, TypeVar

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.services import record_types, records  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.records_shapes import job_types  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e
T = TypeVar("T")


@dataclass(frozen=True)
class World:
    base_url: str
    project: str
    ids: dict[str, str]
    svc: Any


@pytest.fixture
async def world() -> AsyncIterator[World]:
    svc = await _build_aggregator()
    project = str((await svc.create_project("Jobs")).id)
    for name in ("Company", "Contact", "Job"):
        await record_types.define_type(svc, project, job_types("enforce")[name], author="seed")

    async def put(type_name: str, values: dict[str, Any]) -> str:
        made = await records.write_record(
            svc, project, type_name, values, upsert=False, author="seed"
        )
        return str(made.record["id"])

    ids = {"google": await put("Company", {"name": "Google", "website": "g.co"})}
    ids["stripe"] = await put("Company", {"name": "Stripe"})
    for index in range(28):
        await put("Company", {"name": f"Filler {index:02d}"})
    ids["priya"] = await put(
        "Contact", {"name": "Priya", "role": "Recruiter", "company": ids["google"]}
    )
    ids["job"] = await put(
        "Job",
        {
            "title": "Backend Engineer",
            "company": ids["google"],
            "contacts": [ids["priya"]],
            "tags": ["remote"],
        },
    )
    ids["note"] = str((await svc.add_item(title="Interview notes")).id)
    await records.link_record(svc, ids["google"], ids["note"], "related_to")
    async with LiveServer(create_app(service=svc)) as server:
        yield World(base_url=f"http://{server.authority}", project=project, ids=ids, svc=svc)


def _browse(world: World, fn: Callable[[Any], T]) -> T:
    def run() -> T:
        with sync_api.sync_playwright() as pw:
            browser = _launch(pw)
            page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            try:
                out = fn(page)
            finally:
                browser.close()
            # A refused write shows as a console line about its status; only script errors count.
            real = [e for e in errors if "favicon" not in e and "Failed to load resource" not in e]
            assert real == [], errors
            return out

    return _in_browser_thread(run)


def _overview_and_table(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records")
        expect(page.locator("#records-root [data-project]")).to_have_count(1)
        out["current"] = page.locator('.nav-link[href="/records"]').get_attribute("aria-current")
        out["project"] = page.locator("[data-project] h2").inner_text()
        out["types"] = page.locator("[data-type-link]").all_inner_texts()
        out["company_count"] = page.locator('tr[data-type="Company"] .num').inner_text()
        page.locator('[data-type-link="Company"]').click()
        expect(page.locator("#records-title")).to_have_text("Company")
        expect(page.locator("#records-body table.grid tbody tr")).to_have_count(25)
        out["sub"] = page.locator("#sub").inner_text()
        out["more"] = page.locator("#rec-more").count()
        page.locator("#rec-more").click()
        expect(page.locator("#records-body table.grid tbody tr")).to_have_count(30)
        out["more_after"] = page.locator("#rec-more").count()
        page.locator("#rec-q").fill("stri")
        expect(page.locator("#records-body table.grid tbody tr")).to_have_count(1)
        out["found"] = page.locator("#records-body table.grid tbody tr").inner_text()
        page.locator("#rec-q").fill("zebra")
        expect(page.locator("#records-body .empty")).to_be_visible()
        return out

    return _browse(world, go)


async def test_the_overview_lists_types_and_a_table_pages_searches_and_filters(
    world: World,
) -> None:
    out = await asyncio.to_thread(_overview_and_table, world)
    assert out["current"] == "page" and out["project"] == "Jobs"
    assert out["types"] == ["Company", "Contact", "Job"] and out["company_count"] == "30"
    assert out["sub"].startswith("30 records") and out["more"] == 1 and out["more_after"] == 0
    assert "Stripe" in out["found"]


def _create_and_error(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Job")
        expect(page.locator("#records-body table.grid tbody tr")).to_have_count(1)
        page.locator("#rec-new").click()
        expect(page.locator("#record-form")).to_be_visible()
        page.locator("#record-save").click()
        expect(page.locator('[data-error-for="title"]')).to_contain_text("required")
        out["company_error"] = page.locator('[data-error-for="company"]').inner_text()
        out["missing_note"] = page.locator("#record-form-error").inner_text()
        page.locator('#record-form [name="title"]').fill("Platform Engineer")
        page.locator('[data-ref="company"]').fill("Stri")
        page.locator("[data-ref-option]").first.click()
        out["picked"] = page.locator('[data-ref-chosen="company"]').inner_text()
        page.locator('#record-form [name="status"]').select_option("interview")
        page.locator('#record-form [name="tags"]').fill("remote\nnew")
        page.locator("#record-save").click()
        expect(page.locator("#record-dialog")).not_to_be_visible()
        expect(page.locator("#records-body table.grid tbody tr")).to_have_count(2)
        out["toast"] = page.locator(".toast.show").first.inner_text()
        # the same job again is a key clash that names the existing record
        page.locator("#rec-new").click()
        page.locator('#record-form [name="title"]').fill("Platform Engineer")
        page.locator('[data-ref="company"]').fill("Stri")
        page.locator("[data-ref-option]").first.click()
        page.locator("#record-save").click()
        expect(page.locator("#record-form-error")).to_contain_text("already exists")
        out["clash"] = page.locator("#record-form-error").inner_text()
        out["clash_link"] = page.locator("#record-form-error a").count()
        return out

    return _browse(world, go)


async def test_a_record_is_created_through_the_form_and_errors_show_beside_the_field(
    world: World,
) -> None:
    out = await asyncio.to_thread(_create_and_error, world)
    assert "Company" in out["company_error"] or "required" in out["company_error"]
    # E-B17: empty required fields are pointed out before anything is sent, in the phone's words.
    assert out["missing_note"].startswith("Some required fields are empty."), out
    assert "Stripe" in out["picked"]
    assert out["toast"].startswith("Added Job: Platform Engineer")
    assert "already exists ('Platform Engineer')" in out["clash"] and out["clash_link"] == 1
    stored = await world.svc.cache.records.list_records(
        (await record_types.require_type(world.svc, world.project, "Job")).row["id"],
        filters=[],
        sort=None,
        limit=10,
        offset=0,
        include_archived=False,
    )
    assert stored[1] == 2


def _reference_matches(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        page.goto(f"{world.base_url}/records/{world.project}/Job")
        page.locator("#rec-new").click()
        search = page.locator('[data-ref="company"]')
        search.fill("Stri")
        page.locator("[data-ref-option]").first.click()
        search.fill("Stri")
        option = page.locator("[data-ref-option]").first
        expect(option).to_be_visible()
        return {
            "current": option.get_attribute("aria-current"),
            "check": option.locator(".ref-check").count(),
        }

    return _browse(world, go)


async def test_a_reference_search_checks_the_record_already_picked(world: World) -> None:
    # Same as the Android list: the current pick of a one-record field is marked, not offered as new.
    out = await asyncio.to_thread(_reference_matches, world)
    assert out["current"] == "true" and out["check"] == 1, out


def _record_page(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/record/{world.ids['job']}")
        expect(page.locator("#records-title")).to_have_text("Backend Engineer")
        out["sub"] = page.locator("#sub").inner_text()
        out["status"] = page.locator('[data-field="status"]').inner_text()
        out["company_link"] = page.locator('[data-field="company"] a').get_attribute("href")
        out["tags"] = page.locator('[data-field="tags"]').inner_text()
        out["has_salary_row"] = page.locator('[data-field="salary"]').count()
        page.locator("#rec-edit").click()
        page.locator('#record-form [name="status"]').select_option("offer")
        page.locator("#record-save").click()
        expect(page.locator('[data-field="status"]')).to_contain_text("offer")
        page.locator('[data-field="company"] a').click()
        expect(page.locator("#records-title")).to_have_text("Google")
        out["pointed_by"] = page.locator('[data-section="pointed-by"]').inner_text()
        out["links"] = page.locator('[data-section="links"] a').get_attribute("href")
        out["no_violations"] = page.locator('[data-section="violations"]').count()
        # deleting a record others point at is refused, naming and linking them
        page.locator("#rec-delete").click()
        page.locator("#delete-go").click()
        expect(page.locator("#record-form-error li")).not_to_have_count(0)
        out["refused"] = page.locator("#record-form-error").inner_text()
        out["refused_links"] = page.locator("#record-form-error li a").count()
        page.locator("#record-cancel").click()
        page.locator('[data-section="pointed-by"] a', has_text="Backend Engineer").click()
        expect(page.locator("#records-title")).to_have_text("Backend Engineer")
        page.locator("#rec-archive").click()
        expect(page.locator(".toast.show")).to_contain_text("Archived")
        page.locator(".toast.show .btn").click()
        expect(page.locator("#rec-archive")).to_have_text("Archive")
        out["restored"] = page.locator("#rec-archive").inner_text()
        page.goto(f"{world.base_url}/record/nope")
        expect(page.locator("#records-body .empty")).to_be_visible()
        return out

    return _browse(world, go)


async def test_a_record_page_shows_its_context_edits_and_archives_with_undo(world: World) -> None:
    out = await asyncio.to_thread(_record_page, world)
    assert out["sub"].startswith("Job") and out["status"].endswith("applied")
    assert out["company_link"] == f"/record/{world.ids['google']}"
    assert "remote" in out["tags"] and out["has_salary_row"] == 0
    assert "Job" in out["pointed_by"] and "Contact" in out["pointed_by"]
    assert out["links"] == f"/item/{world.ids['note']}" and out["no_violations"] == 0
    assert "Backend Engineer" in out["refused"] and world.ids["google"] not in out["refused"]
    assert out["refused_links"] >= 2
    assert out["restored"] == "Archive"


def _schema_editor(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Company/schema")
        expect(page.locator("#schema-form")).to_be_visible()
        out["mode"] = page.locator("#schema-mode").input_value()
        out["rows"] = page.locator("[data-field-row]").count()
        page.locator("#schema-add-field").click()
        row = page.locator("[data-field-row]").last
        row.locator('[name="name"]').fill("owner")
        row.locator('[name="kind"]').select_option("text")
        page.locator("#schema-save").click()
        expect(page.locator("#schema-history li").first).to_contain_text("Added field owner")
        out["versions"] = page.locator("#schema-history li").count()
        # a bad field name is explained next to the form, nothing is saved
        page.locator("#schema-add-field").click()
        page.locator("[data-field-row]").last.locator('[name="name"]').fill("名前")
        page.locator("#schema-save").click()
        expect(page.locator("#schema-msg")).to_contain_text("name")
        out["bad_name"] = page.locator("#schema-msg").inner_text()
        page.locator("[data-field-row]").last.locator('[name="name"]').fill("id")
        page.locator("#schema-save").click()
        expect(page.locator("#schema-msg")).to_contain_text("already uses")
        out["reserved"] = page.locator("#schema-msg").inner_text()
        page.reload()
        expect(page.locator("#schema-form")).to_be_visible()
        out["rows_after"] = page.locator("[data-field-row]").count()
        return out

    return _browse(world, go)


async def test_the_schema_editor_adds_a_field_records_history_and_explains_a_bad_name(
    world: World,
) -> None:
    out = await asyncio.to_thread(_schema_editor, world)
    assert out["mode"] == "enforce" and out["rows"] == 3
    assert out["versions"] == 2 and "is not a usable field name" in out["bad_name"]
    assert "“id” is a name every record already uses" in out["reserved"]
    assert "_" not in out["reserved"]  # a sentence, not a rule code
    assert out["rows_after"] == 4


def _new_type_and_mode(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/_new/schema")
        expect(page.locator("#schema-form")).to_be_visible()
        page.locator("#schema-name").fill("Idea")
        page.locator("#schema-add-field").click()
        row = page.locator("[data-field-row]").first
        row.locator('[name="name"]').fill("title")
        row.locator('[name="kind"]').select_option("text")
        row.locator('[name="required"]').check()
        page.locator("#schema-save").click()
        page.wait_for_url(f"{world.base_url}/records/{world.project}/Idea")
        out["created"] = page.locator("#records-title").inner_text()
        page.goto(f"{world.base_url}/records/{world.project}/Idea/schema")
        out["mode"] = page.locator("#schema-mode").input_value()
        return out

    return _browse(world, go)


async def test_a_new_type_is_created_from_the_editor_and_starts_in_report_mode(
    world: World,
) -> None:
    out = await asyncio.to_thread(_new_type_and_mode, world)
    assert out == {"created": "Idea", "mode": "report"}


def _every_kind_from_the_editor(world: World) -> dict[str, Any]:
    def details(row: Any) -> list[str]:
        names = row.locator("[data-details] [name]").evaluate_all("els => els.map(e => e.name)")
        return [str(n) for n in names]

    def add(page: Any, name: str, kind: str) -> Any:
        page.locator("#schema-add-field").click()
        row = page.locator("[data-field-row]").last
        row.locator('[name="name"]').fill(name)
        row.locator('[name="kind"]').select_option(kind)
        return row

    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/_new/schema")
        expect(page.locator("#schema-form")).to_be_visible()
        page.locator("#schema-name").fill("Lead")
        add(page, "title", "text")
        stage = add(page, "stage", "enum")
        out["enum_details"] = details(stage)
        for option in ("new", "won"):
            stage.locator('[name="option_new"]').fill(option)
            stage.locator('[name="option_new"]').press("Enter")
        company = add(page, "company", "reference")
        out["reference_details"] = details(company)
        company.locator('[name="target_type"]').select_option("Company")
        company.locator('[name="many"]').check()
        parent = add(page, "parent", "reference")
        # A new type can point at itself: its own name is offered once typed.
        parent.locator('[name="target_type"]').select_option("Lead")
        tags = add(page, "tags", "list")
        out["list_details"] = details(tags)
        # Back to text redraws the text details.
        flip = add(page, "flip", "enum")
        flip.locator('[name="kind"]').select_option("text")
        out["back_to_text"] = details(flip)
        page.locator("#schema-save").click()
        page.wait_for_url(f"{world.base_url}/records/{world.project}/Lead")
        page.goto(f"{world.base_url}/records/{world.project}/Lead/schema")
        rows = page.locator("[data-field-row]")
        expect(rows).to_have_count(6)
        out["saved"] = rows.evaluate_all(
            """rows => rows.map(r => {
                const v = n => { const e = r.querySelector('[name="' + n + '"]'); return e ? (e.type === 'checkbox' ? e.checked : e.value) : null; };
                const opts = [...r.querySelectorAll('[data-opt]')].map(e => e.dataset.opt).join(', ') || null;
                return [v('name'), v('kind'), opts, v('target_type'), v('many'), v('item_kind')];
            })"""
        )
        return out

    return _browse(world, go)


async def test_the_editor_adds_enum_reference_and_list_fields(world: World) -> None:
    out = await asyncio.to_thread(_every_kind_from_the_editor, world)
    assert out["enum_details"] == ["option_new"]
    assert out["reference_details"] == ["target_type", "many"]
    assert out["list_details"] == ["item_kind"]
    assert out["back_to_text"] == ["max_length", "long"]
    assert out["saved"] == [
        ["title", "text", None, None, None, None],
        ["stage", "enum", "new, won", None, None, None],
        ["company", "reference", None, "Company", True, None],
        ["parent", "reference", None, "Lead", False, None],
        ["tags", "list", None, None, None, "text"],
        ["flip", "text", None, None, None, None],
    ]


def _new_field_kinds(world: World) -> dict[str, Any]:
    def add(page: Any, name: str, kind: str) -> Any:
        page.locator("#schema-add-field").click()
        row = page.locator("[data-field-row]").last
        row.locator('[name="name"]').fill(name)
        row.locator('[name="kind"]').select_option(kind)
        return row

    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/_new/schema")
        expect(page.locator("#schema-form")).to_be_visible()
        page.locator("#schema-name").fill("Deal")
        add(page, "name", "text")
        add(page, "closes", "datetime")
        add(page, "site", "url")
        add(page, "contact", "email")
        price = add(page, "price", "money")
        price.locator('[name="currency"]').fill("eur")
        share = add(page, "share", "percent")
        share.locator('[name="precision"]').select_option("1")
        for row in page.locator("[data-field-row]").all():
            if row.locator('[name="name"]').input_value() != "contact":
                row.locator('[name="summary"]').check()
        page.locator("#schema-mode").select_option("enforce")
        page.locator("#schema-save").click()
        page.wait_for_url(f"{world.base_url}/records/{world.project}/Deal")
        page.locator("#rec-new").click()
        form = page.locator("#record-form")
        expect(form).to_be_visible()
        form.locator('[name="name"]').fill("Acme renewal")
        form.locator('[name="closes"]').fill("2026-12-09 10:30")
        form.locator('[name="site"]').fill("https://Acme.example.com/deals/")
        form.locator('[name="contact"]').fill("ann")
        form.locator('[name="price"]').fill("12,50")
        form.locator('[name="share"]').fill("25")
        page.locator("#record-save").click()
        expect(page.locator('[data-error-for="contact"]')).to_contain_text("email address")
        out["email_error"] = page.locator('[data-error-for="contact"]').inner_text()
        form.locator('[name="contact"]').fill("ann@example.com")
        page.locator("#record-save").click()
        expect(page.locator("#record-dialog")).not_to_be_visible()
        row = page.locator("#records-body table.grid tbody tr").first
        out["cells"] = row.locator("td:not(.sel-col)").evaluate_all(
            "tds => tds.map(td => td.innerText.trim())"
        )
        out["link"] = row.locator("a[target=_blank]").get_attribute("rel")
        return out

    return _browse(world, go)


async def test_the_new_field_kinds_from_editor_to_table(world: World) -> None:
    out = await asyncio.to_thread(_new_field_kinds, world)
    assert out["email_error"] == "Contact must be an email address, such as name@example.com."
    name, closes, site, price, share = out["cells"]
    assert name == "Acme renewal"
    assert "10:30" in closes and "Dec" in closes
    assert site == "acme.example.com/deals"
    assert "12.50" in price and ("€" in price or "EUR" in price)
    assert share == "25.0%"
    assert out["link"] == "noopener noreferrer"


def _sort_filter_columns(world: World) -> dict[str, Any]:
    def names(page: Any) -> list[str]:
        cells = page.locator("#records-body tbody tr td:nth-child(2)")
        return [str(t).strip() for t in cells.all_inner_texts()]

    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        table = f"{world.base_url}/records/{world.project}/Company"
        page.goto(table)
        expect(page.locator("#records-body tbody tr")).to_have_count(25)
        name_header = page.locator('th [data-sort="name"]')
        name_header.click()
        name_header = page.locator('th [data-sort="name"]')
        name_header.click()
        expect(page.locator('th[aria-sort="descending"]')).to_have_count(1)
        out["first_desc"] = names(page)[0]
        page.locator("#rec-filter").click()
        menu = page.locator("#filter-menu")
        expect(menu).to_be_visible()
        out["ops"] = menu.locator('[data-part="op"] option').all_inner_texts()
        menu.locator("[data-filter-value]").fill("Filler 1")
        menu.locator("[data-apply]").click()
        expect(page.locator("#sub")).to_contain_text("10 records")
        out["chip"] = page.locator("[data-filter-chip]").inner_text()
        out["filter_button"] = page.locator("#rec-filter").inner_text()
        page.locator("#rec-display").click()
        page.locator('#display-menu input[value="website"]').check()
        page.keyboard.press("Escape")
        expect(page.locator("#records-body thead th:not(.sel-col)")).to_have_count(2)
        out["url"] = page.url.split("?", 1)[1]
        page.reload()
        expect(page.locator("#sub")).to_contain_text("10 records")
        out["after_reload"] = {
            "headers": [
                "".join(t.split())
                for t in page.locator("#records-body thead th:not(.sel-col)").all_inner_texts()
            ],
            "first": names(page)[0],
            "chip": page.locator("[data-filter-chip]").inner_text(),
        }
        page.locator("[data-unfilter]").click()
        expect(page.locator("#sub")).to_contain_text("30 records")
        page.locator("#rec-more").click()
        expect(page.locator("#records-body tbody tr")).to_have_count(30)
        out["paged_last"] = names(page)[-1]
        page.goto(table + "?f=gone:eq:x&sort=name:asc")
        expect(page.locator("#rec-dropped")).to_be_visible()
        out["dropped"] = page.locator("#rec-dropped").inner_text()
        out["sorted_asc_first"] = names(page)[0]
        return out

    return _browse(world, go)


async def test_the_table_sorts_filters_and_picks_columns_and_keeps_them_in_the_url(
    world: World,
) -> None:
    out = await asyncio.to_thread(_sort_filter_columns, world)
    assert out["first_desc"] == "Stripe"
    assert out["ops"] == ["contains", "is", "is not"]
    assert out["chip"].startswith("Name contains Filler 1")
    assert out["filter_button"] == "Filter · 1"
    assert out["url"] == "sort=name%3Adesc&f=name%3Acontains%3AFiller+1&cols=name%2Cwebsite"
    assert out["after_reload"] == {
        "headers": ["Name↓", "Website"],
        "first": "Filler 19",
        "chip": out["chip"],
    }
    assert out["paged_last"] == "Filler 00"
    assert out["dropped"].startswith("1 saved setting no longer applies")
    assert out["sorted_asc_first"] == "Filler 00"


def _saved_views(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        table = f"{world.base_url}/records/{world.project}/Company"
        page.goto(table + "?sort=name:desc")
        expect(page.locator("#records-body tbody tr")).to_have_count(25)
        out["strip_hidden"] = page.locator("#rec-views").is_hidden()
        page.goto(table)
        expect(page.locator("#records-body tbody tr")).to_have_count(25)
        page.locator("#rec-display").click()
        expect(page.locator("#display-menu")).to_be_visible()
        out["save_on_plain_table"] = page.locator("#rec-save-view").is_visible()
        page.keyboard.press("Escape")
        page.goto(table + "?sort=name:desc")
        expect(page.locator("#records-body tbody tr")).to_have_count(25)
        page.locator("#rec-display").click()
        page.locator("#rec-save-view").click()
        page.locator("#vd-name").fill("Z first")
        page.locator("#vd-save").click()
        expect(page.locator("#rec-views [data-view-id]")).to_have_count(1)
        out["selected_after_save"] = page.locator('#rec-views [aria-selected="true"]').inner_text()
        expect(page.locator("#rec-save-view")).to_be_hidden()
        page.goto(table)
        expect(page.locator("#rec-views [data-view-id]")).to_have_count(1)
        out["selected_on_plain_url"] = page.locator(
            '#rec-views [aria-selected="true"]'
        ).inner_text()
        page.locator("#rec-views [data-view-id]").click()
        expect(page.locator('th[aria-sort="descending"]')).to_have_count(1)
        out["url"] = page.url.split("?", 1)[1]
        page.locator("#rec-display").click()
        page.locator("#display-menu [data-view-del]").click()
        toast = page.locator(".toast.show", has_text="Z first")
        expect(toast).to_be_visible()
        out["toast"] = toast.inner_text()
        expect(page.locator("#rec-views")).to_be_hidden()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#rec-views [data-view-id]")).to_have_count(1)
        out["back"] = page.locator("#rec-views [data-view-id]").inner_text()
        return out

    return _browse(world, go)


async def test_a_table_view_is_saved_opened_removed_and_undone(world: World) -> None:
    out = await asyncio.to_thread(_saved_views, world)
    assert out["strip_hidden"] is True
    assert out["save_on_plain_table"] is False
    assert out["selected_after_save"] == "Z first"
    assert out["selected_on_plain_url"] == "All"
    assert out["url"] == "sort=name%3Adesc"
    assert out["toast"].startswith("Removed view: Z first")
    assert out["back"] == "Z first"


def _bulk_actions(world: World) -> dict[str, Any]:
    def websites(page: Any) -> list[Any]:
        found = page.evaluate(
            """([project]) => fetch('/api/v1/records/find', {method: 'POST',
              headers: {'Content-Type': 'application/json', 'X-Requested-With': 'NotesMCP'},
              body: JSON.stringify({project_id: project, type_name: 'Company', limit: 3,
                                    fields: ['name', 'website']})}).then(r => r.json())""",
            [world.project],
        )
        return [row.get("website") for row in found["items"]]

    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Company")
        rows = page.locator("#records-body tbody tr")
        expect(rows).to_have_count(25)
        out["bar_before"] = page.locator("#rec-bulk").is_visible()
        rows.nth(0).locator("[data-pick]").click()
        rows.nth(2).locator("[data-pick]").click(modifiers=["Shift"])
        expect(page.locator("#rec-bulk-n")).to_have_text("3 selected")
        out["bar"] = page.locator("#rec-bulk").inner_text()
        page.locator('[data-rbulk="set"]').click()
        page.locator("#bulk-field").select_option("website")
        page.locator("#f-website").fill("x.example.com")
        page.locator("#bulk-set-go").click()
        toast = page.locator(".toast.show", has_text="Set Website")
        expect(toast).to_be_visible()
        out["set_toast"] = toast.inner_text()
        out["after_set"] = websites(page)
        out["bar_after_set"] = page.locator("#rec-bulk").is_visible()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator(".toast.show", has_text="Set Website")).to_have_count(0)
        page.wait_for_function(
            "() => !document.querySelector('#records-body').classList.contains('is-searching')"
        )
        out["after_undo"] = websites(page)
        rows.nth(0).locator("[data-pick]").click()
        page.locator('[data-rbulk="all"]').click()
        expect(page.locator("#rec-bulk-n")).to_have_text("All 30 records selected")
        page.locator('[data-rbulk="archive"]').click()
        archived = page.locator(".toast.show", has_text="Archived 30 records")
        expect(archived).to_be_visible()
        expect(page.locator("#sub")).to_contain_text("0 records")
        archived.get_by_role("button", name="Undo").click()
        expect(page.locator("#sub")).to_contain_text("30 records")
        rows.nth(0).locator("[data-pick]").click()
        rows.nth(1).locator("[data-pick]").click()
        page.locator('[data-rbulk="delete"]').click()
        out["confirm"] = page.locator("#record-dialog-title").inner_text()
        page.locator("#bulk-delete-go").click()
        deleted = page.locator(".toast.show", has_text="Deleted")
        expect(deleted).to_be_visible()
        out["delete_toast"] = deleted.inner_text()
        expect(page.locator("#rec-bulk-n")).to_have_text("1 selected")
        out["why"] = page.locator(".row-why").inner_text()
        expect(page.locator("#record-dialog")).to_be_hidden()
        page.keyboard.press("Escape")
        expect(page.locator("#rec-bulk")).to_be_hidden()
        return out

    return _browse(world, go)


async def test_rows_are_picked_and_changed_together_with_undo(world: World) -> None:
    out = await asyncio.to_thread(_bulk_actions, world)
    assert out["bar_before"] is False
    assert "Select all 30" in out["bar"] and "Set field" in out["bar"]
    assert out["set_toast"].startswith("Set Website to x.example.com on 3 records")
    assert out["after_set"] == ["x.example.com"] * 3
    assert out["bar_after_set"] is False
    assert out["after_undo"] == ["g.co", None, None]
    assert out["confirm"] == "Delete 2 records for good?"
    assert out["delete_toast"].startswith(
        "Deleted 1 record; 1 could not be changed. It is still selected."
    )
    assert "used by" in out["why"] and "Priya" in out["why"]


def _step_past_the_loaded_rows(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Company?q=Filler")
        rows = page.locator("#records-body tbody tr")
        expect(rows).to_have_count(25)
        ids = page.eval_on_selector_all(
            "#records-body tbody tr", "(rs) => rs.map((r) => r.dataset.id)"
        )
        rows.nth(24).locator("a").first.click()
        page.wait_for_url(f"**/record/{ids[24]}")
        pager = page.locator("#list-pager")
        expect(pager).to_contain_text("25 of 28")
        out["back"] = pager.get_by_role("link", name="Back to list").get_attribute("href")
        page.locator("body").press("]")
        page.wait_for_url(lambda url: "/record/" in url and not url.endswith(ids[24]))
        expect(page.locator("#list-pager")).to_contain_text("26 of 28")
        out["next_title"] = page.locator("#records-title").inner_text()
        page.locator("body").press("[")
        page.wait_for_url(f"**/record/{ids[24]}")
        page.goto(f"{world.base_url}/record/{ids[0]}")
        expect(page.locator("#records-title")).not_to_have_text("")
        out["direct_hidden"] = page.locator("#list-pager").is_hidden()
        return out

    return _browse(world, go)


async def test_a_record_opened_from_the_table_steps_past_the_loaded_page(world: World) -> None:
    out = await asyncio.to_thread(_step_past_the_loaded_rows, world)
    assert out["back"] == f"/records/{world.project}/Company?q=Filler"
    assert out["next_title"].startswith("Filler")
    assert out["direct_hidden"] is True


def _violations_and_refusal(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Loose")
        expect(page.locator("#records-title")).to_have_text("Loose")
        expect(page.locator("#rec-violations")).to_contain_text("1 record")
        out["button"] = page.locator("#rec-violations").inner_text()
        page.locator("#rec-violations").click()
        expect(page.locator("#rec-violations-panel")).to_contain_text("-3")
        out["panel"] = page.locator("#rec-violations-panel").inner_text()
        page.goto(f"{world.base_url}/records")
        out["overview"] = page.locator("tr[data-type=Loose]").inner_text()
        page.goto(f"{world.base_url}/records/{world.project}/Loose/schema")
        page.locator("#schema-mode").select_option("enforce")
        page.locator("#schema-save").click()
        expect(page.locator("#schema-msg")).to_contain_text("record")
        out["refused"] = page.locator("#schema-msg").inner_text()
        return out

    return _browse(world, go)


async def test_records_that_break_a_type_are_listed_and_enforce_is_refused_until_fixed(
    world: World,
) -> None:
    from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef

    loose = RecordTypeDef(
        name="Loose",
        purpose="",
        fields=(FieldDef("n", FieldKind.NUMBER, minimum=0),),
        summary_fields=("n",),
        mode="report",
    )
    await record_types.define_type(world.svc, world.project, loose, author="seed")
    await records.write_record(world.svc, world.project, "Loose", {"n": -3}, author="seed")
    out = await asyncio.to_thread(_violations_and_refusal, world)
    assert "minimum" in out["panel"] or "at least" in out["panel"] or "-3" in out["panel"]
    assert "1 record" in out["refused"]
    # The same words as the Android app, with the verb agreeing with the count (C-B8).
    assert out["button"] == "1 record breaks a rule" and "1 record breaks a rule" in out["overview"]


def _archived_reference(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        page.goto(f"{world.base_url}/record/{world.ids['job']}")
        expect(page.locator('[data-field="company"] a')).to_have_text("Google")
        return {"company": page.locator('[data-field="company"]').inner_text()}

    return _browse(world, go)


async def test_a_reference_to_an_archived_record_says_archived(world: World) -> None:
    await records.archive_record(world.svc, world.ids["google"], True)
    out = await asyncio.to_thread(_archived_reference, world)
    assert out["company"].rstrip().endswith("Google (archived)"), out


def _phone_tables(world: World) -> dict[str, Any]:
    def run() -> dict[str, Any]:
        out: dict[str, Any] = {}
        with sync_api.sync_playwright() as pw:
            browser = _launch(pw)
            page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
            page.goto(f"{world.base_url}/records")
            expect(page.locator("[data-type-link=Job]")).to_be_visible()
            out["overview_head"] = page.locator("#records-body thead").first.is_visible()
            out["overview_row"] = page.locator("tr[data-type=Job]").inner_text()
            page.goto(f"{world.base_url}/records/{world.project}/Job")
            first = page.locator("#records-body tbody tr").first
            expect(first).to_be_visible()
            out["table_head"] = page.locator("#records-body thead").is_visible()
            out["table_row"] = first.inner_text().strip()
            out["row_top"] = first.bounding_box()["y"]
            out["scrolls_sideways"] = page.evaluate(
                "() => document.documentElement.scrollWidth > window.innerWidth"
            )
            browser.close()
        return out

    return _in_browser_thread(run)


async def test_records_tables_on_a_phone_have_no_header_and_label_their_values(
    world: World,
) -> None:
    out = await asyncio.to_thread(_phone_tables, world)
    assert not out["overview_head"] and not out["table_head"], out
    assert "Records 1" in out["overview_row"] and "Mode enforce" in out["overview_row"], out
    assert out["table_row"].startswith("Backend Engineer") and "Status applied" in out["table_row"]
    assert out["row_top"] < 844 / 3, out
    assert not out["scrolls_sideways"], out


def _rejected_then_saved_once(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        posts: list[Any] = []
        hold = {"on": False}

        def count(route: Any) -> None:
            posts.append(route)
            if not hold["on"]:
                route.continue_()

        page.route("**/api/v1/record-types", count)
        page.goto(f"{world.base_url}/records/{world.project}/_new/schema")
        expect(page.locator("#schema-form")).to_be_visible()
        page.locator("#schema-name").fill("Deal")
        page.locator("#schema-add-field").click()
        row = page.locator("[data-field-row]").last
        row.locator('[name="name"]').fill("stage")
        row.locator('[name="kind"]').select_option("enum")
        page.locator("#schema-save").click()
        # A rejected save says why, in words, and the editor stays open.
        expect(page.locator("#schema-msg")).to_have_text("Stage needs at least one option.")
        out["enabled_after_error"] = page.locator("#schema-save").is_enabled()
        for option in ("open", "won"):
            row.locator('[name="option_new"]').fill(option)
            row.locator('[name="option_new"]').press("Enter")
        posts.clear()
        hold["on"] = True
        page.locator("#schema-save").click()
        page.wait_for_timeout(200)
        # Pressed again while the first save is still waiting on the server.
        page.locator("#schema-save").click(force=True)
        page.wait_for_timeout(200)
        out["posts"] = len(posts)
        hold["on"] = False
        for route in posts:
            route.continue_()
        page.wait_for_url(f"{world.base_url}/records/{world.project}/Deal")
        return out

    return _browse(world, go)


async def test_a_rejected_type_save_says_why_and_a_double_click_saves_once(world: World) -> None:
    out = await asyncio.to_thread(_rejected_then_saved_once, world)
    assert out == {"enabled_after_error": True, "posts": 1}


def _reference_by_keyboard(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Job")
        expect(page.locator("#records-body table.grid tbody tr")).to_have_count(1)
        page.locator("#rec-new").click()
        search = page.locator('[data-ref="company"]')
        search.fill("Filler 0")
        expect(page.locator("[data-ref-option]").first).to_be_visible()
        out["role"] = search.get_attribute("role")
        out["expanded"] = search.get_attribute("aria-expanded")
        page.keyboard.press("ArrowDown")
        active = search.get_attribute("aria-activedescendant")
        out["active_text"] = page.locator(f"#{active}").inner_text()
        page.keyboard.press("Enter")
        out["dialog_open"] = page.locator("#record-dialog").is_visible()
        out["picked"] = page.locator('[data-ref-chosen="company"]').inner_text()
        out["focus_after_pick"] = page.evaluate("document.activeElement.getAttribute('data-ref')")
        search.fill("Stri")
        expect(page.locator("[data-ref-option]").first).to_be_visible()
        page.keyboard.press("Escape")
        out["menu_after_escape"] = page.locator('[data-ref-menu="company"]').is_visible()
        out["dialog_after_escape"] = page.locator("#record-dialog").is_visible()
        page.locator('[data-ref="company"]').fill("")
        page.keyboard.press("Enter")
        out["dialog_after_empty_enter"] = page.locator("#record-dialog").is_visible()
        return out

    return _browse(world, go)


async def test_a_reference_is_picked_by_keyboard_and_enter_never_saves_the_form(
    world: World,
) -> None:
    out = await asyncio.to_thread(_reference_by_keyboard, world)
    assert out["role"] == "combobox" and out["expanded"] == "true"
    assert out["active_text"] == "Filler 01", "ArrowDown moves from the first option to the second"
    assert out["dialog_open"] is True, "Enter picks, it does not save"
    assert out["picked"].startswith("Filler 01")
    assert out["focus_after_pick"] == "company"
    assert out["menu_after_escape"] is False and out["dialog_after_escape"] is True
    assert out["dialog_after_empty_enter"] is True, "Enter in an empty search does not save"


def _rule_breaks_in_view(world: World, broken: str) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Gauge")
        expect(page.locator("#records-body tbody tr")).to_have_count(2)
        out["row_marks"] = page.eval_on_selector_all(
            "#records-body tbody tr",
            "(rs) => rs.map((r) => [r.dataset.id, r.querySelector('.row-why')?.textContent || ''])",
        )
        button = page.locator("#rec-violations")
        out["expanded_before"] = button.get_attribute("aria-expanded")
        button.click()
        expect(page.locator("#rec-violations-panel li").first).to_be_visible()
        out["expanded_after"] = button.get_attribute("aria-expanded")
        out["panel_lines"] = page.locator("#rec-violations-panel li").count()
        page.goto(f"{world.base_url}/record/{broken}")
        expect(page.locator('[data-field="n"]')).to_be_visible()
        out["field_note"] = page.locator('[data-field="n"] .due-over').inner_text()
        out["summary_first"] = page.evaluate(
            """() => {
              const s = document.querySelector('[data-section="violations"]');
              const t = document.querySelector('#records-body table');
              return !!s && !!(s.compareDocumentPosition(t) & Node.DOCUMENT_POSITION_FOLLOWING);
            }"""
        )
        page.locator("#rec-edit").click()
        out["prefilled"] = page.locator('[data-error-for="n"]').inner_text()
        page.locator("#record-cancel").click()
        page.goto(f"{world.base_url}/records/{world.project}/Gauge")
        page.locator("#rec-new").click()
        page.locator('#record-form [name="n"]').fill("-7")
        page.locator("#record-save").click()
        toast = page.locator(".toast-stack .toast").last
        expect(toast).to_be_visible()
        out["toast"] = toast.inner_text()
        out["toast_open"] = toast.get_by_role("button", name="Open").count()
        return out

    return _browse(world, go)


async def test_rule_breaks_show_in_the_table_the_record_the_form_and_the_toast(
    world: World,
) -> None:
    from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef

    gauge = RecordTypeDef(
        name="Gauge",
        purpose="",
        fields=(FieldDef("n", FieldKind.NUMBER, minimum=0),),
        summary_fields=("n",),
        mode="report",
    )
    await record_types.define_type(world.svc, world.project, gauge, author="seed")
    good = await records.write_record(world.svc, world.project, "Gauge", {"n": 4}, author="seed")
    bad = await records.write_record(world.svc, world.project, "Gauge", {"n": -3}, author="seed")
    broken = str(bad.record["id"])
    out = await asyncio.to_thread(_rule_breaks_in_view, world, broken)
    marks = dict(out["row_marks"])
    assert marks[broken] == "breaks 1 rule" and marks[str(good.record["id"])] == ""
    assert (out["expanded_before"], out["expanded_after"]) == ("false", "true")
    assert out["panel_lines"] == 1
    assert out["field_note"] and out["summary_first"] is True
    assert out["prefilled"] == out["field_note"]
    assert out["toast"].startswith("Added Gauge: ") and " · breaks 1 rule" in out["toast"]
    assert out["toast_open"] == 1


def _invalid_values(world: World, broken: str) -> dict[str, Any]:
    probe = """() => [...document.querySelectorAll('#records-body td, #records-body [data-field] td')]
        .map((td) => ({ text: td.textContent, links: [...td.querySelectorAll('a.link')]
          .map((a) => a.getAttribute('href')) }))"""

    def go(page: Any) -> dict[str, Any]:
        page.goto(f"{world.base_url}/records/{world.project}/Odd")
        expect(page.locator("#records-body tbody tr")).to_have_count(2)
        table = page.evaluate(probe)
        page.goto(f"{world.base_url}/record/{broken}")
        expect(page.locator('[data-field="site"]')).to_be_visible()
        return {"table": table, "record": page.evaluate(probe)}

    return _browse(world, go)


async def test_invalid_values_show_as_typed_and_are_never_links(world: World) -> None:
    from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef

    odd = RecordTypeDef(
        name="Odd",
        purpose="",
        fields=(
            FieldDef("label", FieldKind.TEXT),
            FieldDef("site", FieldKind.URL),
            FieldDef("mail", FieldKind.EMAIL),
            FieldDef("price", FieldKind.MONEY),
        ),
        summary_fields=("label", "site", "mail", "price"),
        mode="report",
    )
    await record_types.define_type(world.svc, world.project, odd, author="seed")
    good = {
        "label": "good",
        "site": "https://example.com/a",
        "mail": "a@example.com",
        "price": {"amount": "12.50", "currency": "EUR"},
    }
    await records.write_record(world.svc, world.project, "Odd", good, author="seed")
    bad = {
        "label": "bad",
        "site": "docs/proposal",
        "mail": "not-an-email",
        "price": {"amount": "12.5x"},
    }
    made = await records.write_record(world.svc, world.project, "Odd", bad, author="seed")
    out = await asyncio.to_thread(_invalid_values, world, str(made.record["id"]))
    for where in ("table", "record"):
        text = " ".join(c["text"] for c in out[where])
        links = [h for c in out[where] for h in c["links"]]
        assert "undefined" not in text, where
        assert "12.5x" in text and "docs/proposal" in text and "not-an-email" in text, where
        assert "docs/proposal" not in links and "mailto:not-an-email" not in links, where
    good_links = [h for c in out["table"] for h in c["links"]]
    assert "https://example.com/a" in good_links and "mailto:a@example.com" in good_links


def _phone_breaks(world: World) -> dict[str, Any]:
    def run() -> dict[str, Any]:
        out: dict[str, Any] = {}
        with sync_api.sync_playwright() as pw:
            browser = _launch(pw)
            page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
            page.goto(f"{world.base_url}/records/{world.project}/Gauge")
            first = page.locator("#records-body tbody tr").first
            expect(first).to_be_visible()
            expect(page.locator("#rec-violations")).to_be_visible()
            out["row_top"] = first.bounding_box()["y"]
            out["chip_height"] = page.locator("#rec-violations").bounding_box()["height"]
            browser.close()
        return out

    return _in_browser_thread(run)


async def test_a_type_with_rule_breaks_still_starts_its_rows_in_the_top_third_on_a_phone(
    world: World,
) -> None:
    from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef

    gauge = RecordTypeDef(
        name="Gauge",
        purpose="",
        fields=(FieldDef("n", FieldKind.NUMBER, minimum=0),),
        summary_fields=("n",),
        mode="report",
    )
    await record_types.define_type(world.svc, world.project, gauge, author="seed")
    for value in (4, -3, -5):
        await records.write_record(world.svc, world.project, "Gauge", {"n": value}, author="seed")
    out = await asyncio.to_thread(_phone_breaks, world)
    assert out["row_top"] < 844 / 3, out
    assert out["chip_height"] <= 32, out


def _column_keys(world: World) -> dict[str, Any]:
    focused = "() => { const el = document.activeElement; return el.value || el.textContent; }"

    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/Company")
        expect(page.locator("#records-body tbody tr")).to_have_count(25)
        page.locator("#rec-display").click()
        box = page.locator('#display-menu input[value="website"]')
        box.focus()
        with page.expect_response(lambda r: "/records/find" in r.url):
            page.keyboard.press("Space")
        expect(page.locator('#display-menu input[value="website"]')).to_be_checked()
        out["after_tick"] = page.evaluate(focused)
        page.locator("[data-cols-reset]").focus()
        with page.expect_response(lambda r: "/records/find" in r.url):
            page.keyboard.press("Enter")
        expect(page.locator('#display-menu input[value="website"]')).not_to_be_checked()
        out["after_reset"] = page.evaluate(focused)
        return out

    return _browse(world, go)


async def test_column_choices_keep_keyboard_focus_after_the_menu_redraws(world: World) -> None:
    out = await asyncio.to_thread(_column_keys, world)
    assert out == {"after_tick": "website", "after_reset": "Default columns"}


def _key_and_list_rules(world: World) -> dict[str, Any]:
    def add(page: Any, name: str, kind: str) -> Any:
        page.locator("#schema-add-field").click()
        row = page.locator("[data-field-row]").last
        row.locator('[name="name"]').fill(name)
        row.locator('[name="kind"]').select_option(kind)
        return row

    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        page.goto(f"{world.base_url}/records/{world.project}/_new/schema")
        expect(page.locator("#schema-form")).to_be_visible()
        page.locator("#schema-name").fill("Ticket")
        key_ok = {}
        for kind in ("money", "percent", "boolean", "reference"):
            row = add(page, f"f_{kind}", kind)
            key_ok[kind] = row.locator('[name="key"]').is_enabled()
            row.locator("[data-remove-field]").click()
        out["key_ok"] = key_ok
        company = add(page, "company", "reference")
        company.locator('[name="target_type"]').select_option("Company")
        company.locator('[name="key"]').check()
        out["key_ticks_required"] = company.locator('[name="required"]').is_checked()
        # Many links cannot identify a record; ticking Many takes the key away.
        company.locator('[name="many"]').check()
        out["many_key"] = [
            company.locator('[name="key"]').is_enabled(),
            company.locator('[name="key"]').is_checked(),
        ]
        company.locator('[name="many"]').uncheck()
        company.locator('[name="key"]').check()
        body = add(page, "body", "text")
        body.locator('[name="summary"]').check()
        body.locator('[name="long"]').check()
        out["long_in_lists"] = [
            body.locator('[name="summary"]').is_enabled(),
            body.locator('[name="summary"]').is_checked(),
        ]
        out["long_key"] = body.locator('[name="key"]').is_enabled()
        page.locator("#schema-save").click()
        page.wait_for_url(f"{world.base_url}/records/{world.project}/Ticket")
        return out

    return _browse(world, go)


async def test_the_editor_offers_the_servers_key_and_list_rules(world: World) -> None:
    out = await asyncio.to_thread(_key_and_list_rules, world)
    assert out["key_ok"] == {
        "money": False,
        "percent": False,
        "boolean": False,
        "reference": True,
    }
    assert out["key_ticks_required"] is True and out["many_key"] == [False, False]
    assert out["long_in_lists"] == [False, False] and out["long_key"] is True


def _draft_survives(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        page.goto(f"{world.base_url}/record/{world.ids['job']}")
        expect(page.locator("#cm-text")).to_be_visible()
        page.locator("#cm-text").fill("Half a thought")
        out: dict[str, Any] = {"unsaved": page.evaluate("NM.unsaved && NM.unsaved()")}
        page.locator("#rec-edit").click()
        page.locator('#record-form [name="status"]').select_option("offer")
        page.locator("#record-save").click()
        expect(page.locator('[data-field="status"]')).to_contain_text("offer")
        out["after_edit"] = page.locator("#cm-text").input_value()
        page.locator("#cm-text").fill("Half a thought")
        page.locator("#rec-archive").click()
        expect(page.locator("#rec-archive")).to_have_text("Restore")
        out["after_archive"] = page.locator("#cm-text").input_value()
        return out

    return _browse(world, go)


async def test_editing_or_archiving_a_record_keeps_the_comment_being_typed(world: World) -> None:
    out = await asyncio.to_thread(_draft_survives, world)
    assert out == {
        "unsaved": True,
        "after_archive": "Half a thought",
        "after_edit": "Half a thought",
    }


def _archive_type(world: World) -> dict[str, Any]:
    def go(page: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        # Company is pointed at by Contact and Job: the dialog names them and nothing changes.
        page.goto(f"{world.base_url}/records/{world.project}/Company/schema")
        page.get_by_role("button", name="Archive type…").click()
        page.locator("#archive-type-go").click()
        expect(page.locator("#record-form-error")).to_contain_text("point")
        out["refused"] = page.locator("#record-form-error").inner_text()
        page.locator("#record-cancel").click()
        page.goto(f"{world.base_url}/records/{world.project}/Job/schema")
        page.get_by_role("button", name="Archive type…").click()
        out["question"] = page.locator("#record-dialog-title").inner_text()
        out["danger"] = page.locator("#archive-type-go.danger").count()
        page.locator("#archive-type-go").click()
        toast = page.locator(".toast.show", has_text="Archived type: Job")
        expect(toast).to_be_visible()
        expect(page.locator("#schema-restore")).to_be_visible()
        toast.get_by_role("button", name="Undo").click()
        expect(page.locator("#schema-form")).to_be_visible()
        out["restored"] = page.locator(".toast.show", has_text="Restored type: Job").count()
        return out

    return _browse(world, go)


async def test_a_record_type_is_archived_from_its_schema_page_and_restored(
    world: World,
) -> None:
    out = await asyncio.to_thread(_archive_type, world)
    assert "Contact" in out["refused"] and "Job" in out["refused"], out
    assert out["question"] == "Archive Job with 1 record?", out
    assert out["danger"] == 1 and out["restored"] == 1, out
    # Undo restored it: an archived type would not be found.
    await record_types.require_type(world.svc, world.project, "Job")
