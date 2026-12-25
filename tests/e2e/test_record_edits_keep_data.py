# ruff: noqa: F811
"""Editing a record or its type in the browser never loses a value the person did not touch."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, TypeVar

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef  # noqa: E402
from notesmcp.security.scope import acting_as  # noqa: E402
from notesmcp.services import record_types, records  # noqa: E402
from tests.e2e.test_live_activity import AGENT  # noqa: E402
from tests.e2e.test_records_ui import World, _browse, world  # noqa: E402, F401

pytestmark = pytest.mark.e2e
T = TypeVar("T")

DEAL = RecordTypeDef(
    name="Deal",
    purpose="deals",
    fields=(
        FieldDef("title", FieldKind.TEXT, required=True),
        FieldDef("stage", FieldKind.ENUM, options=("new", "won")),
        FieldDef("amount", FieldKind.NUMBER),
        FieldDef("closes", FieldKind.DATE),
    ),
)
STRAY = {"title": "Acme", "stage": "legacy", "amount": 40, "closes": "soon"}


async def _deal(world: World, values: dict[str, Any]) -> tuple[str, str]:
    row = await record_types.define_type(world.svc, world.project, DEAL, author="seed")
    made = await records.write_record(world.svc, world.project, "Deal", values, author="seed")
    return str(row["id"]), str(made.record["id"])


async def _run(world: World, fn: Callable[[Any], T]) -> T:
    return await asyncio.to_thread(_browse, world, fn)


async def _data(world: World, record_id: str) -> dict[str, Any]:
    stored = await world.svc.cache.records.get_record(record_id)
    return dict(stored["data"])


def _open_form(page: Any, world: World, record_id: str) -> None:
    page.goto(f"{world.base_url}/record/{record_id}")
    page.locator("#rec-edit").click()
    expect(page.locator("#record-form")).to_be_visible()


async def test_editing_the_title_leaves_values_the_form_cannot_offer(world: World) -> None:
    _, rid = await _deal(world, STRAY)

    def go(page: Any) -> list[str]:
        _open_form(page, world, rid)
        shown = [page.locator(f"#f-{name}").input_value() for name in ("stage", "closes")]
        page.locator("#f-title").fill("Acme 2")
        page.locator("#record-save").click()
        expect(page.locator("#record-dialog")).to_be_hidden()
        return shown

    assert await _run(world, go) == ["legacy", "soon"]
    assert await _data(world, rid) == {**STRAY, "title": "Acme 2"}


async def test_a_half_typed_number_is_an_error_not_an_empty_field(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme", "amount": 40})

    def go(page: Any) -> None:
        _open_form(page, world, rid)
        page.locator("#f-amount").select_text()
        page.keyboard.type("4-5")
        page.locator("#record-save").click()
        expect(page.locator('[data-error-for="amount"]')).to_contain_text("must be a number")

    await _run(world, go)
    assert (await _data(world, rid))["amount"] == 40


async def test_a_half_typed_number_never_clears_the_field_on_picked_records(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme", "amount": 40})

    def go(page: Any) -> None:
        page.goto(f"{world.base_url}/records/{world.project}/Deal")
        page.locator("tr[data-id] [data-pick]").check(force=True)
        page.locator('[data-rbulk="set"]').click()
        page.locator("#bulk-field").select_option("amount")
        page.locator("#f-amount").focus()
        page.keyboard.type("4-5")
        page.locator("#bulk-set-go").click()
        expect(page.locator("#record-form-error")).to_contain_text("must be a number")

    await _run(world, go)
    assert (await _data(world, rid))["amount"] == 40


async def test_after_a_conflict_the_form_opens_again_with_the_latest(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme", "amount": 40})

    def go(page: Any) -> str:
        page.route("**/api/v1/events**", lambda route: route.abort())
        _open_form(page, world, rid)
        page.request.post(
            f"{world.base_url}/api/v1/records",
            data={
                "project_id": world.project,
                "type_name": "Deal",
                "record_id": rid,
                "values": {"amount": 5},
            },
            headers={"X-Requested-With": "NotesMCP"},
        )
        page.locator("#f-title").fill("Mine")
        page.locator("#record-save").click()
        expect(page.locator("#record-form-error")).to_contain_text("changed somewhere else")
        page.locator("#record-cancel").click()
        page.locator("#confirm-ok").click()
        expect(page.locator("#record-dialog")).to_be_hidden()
        expect(page.locator('tr[data-field="amount"] td')).to_have_text("5")
        page.locator("#rec-edit").click()
        page.locator("#f-title").fill("Mine again")
        amount = page.locator("#f-amount").input_value()
        page.locator("#record-save").click()
        expect(page.locator("#record-dialog")).to_be_hidden()
        return str(amount)

    assert await _run(world, go) == "5"
    assert await _data(world, rid) == {"title": "Mine again", "amount": 5}


async def test_undoing_a_board_move_restores_the_value_the_card_had(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme", "stage": "legacy"})

    def go(page: Any) -> None:
        page.goto(f"{world.base_url}/records/{world.project}/Deal?layout=board&by=stage")
        page.drag_and_drop(f'[data-card="{rid}"]', '[data-col="won"]')
        toast = page.locator(".toast").last
        expect(toast).to_contain_text("Moved to won: Acme")
        with page.expect_response(lambda r: r.request.method == "POST" and "/records" in r.url):
            toast.get_by_role("button", name="Undo").click()
        expect(page.locator(f'[data-card="{rid}"]')).to_contain_text("legacy")

    await _run(world, go)
    assert (await _data(world, rid))["stage"] == "legacy"


@pytest.mark.parametrize("way", ["Escape", "Cancel"])
async def test_leaving_a_filled_record_form_asks_first(world: World, way: str) -> None:
    _, rid = await _deal(world, {"title": "Acme"})

    def leave(page: Any) -> None:
        if way == "Escape":
            page.keyboard.press("Escape")
        else:
            page.locator("#record-cancel").click()

    def go(page: Any) -> str:
        _open_form(page, world, rid)
        leave(page)
        expect(page.locator("#record-dialog")).to_be_hidden()
        page.locator("#rec-edit").click()
        page.locator("#f-title").fill("Half done")
        leave(page)
        expect(page.locator("#confirm-dialog")).to_contain_text("Discard your changes?")
        page.keyboard.press("Escape")
        expect(page.locator("#confirm-dialog")).to_be_hidden()
        kept = page.locator("#f-title").input_value()
        leave(page)
        page.locator("#confirm-ok").click()
        expect(page.locator("#record-dialog")).to_be_hidden()
        return str(kept)

    assert await _run(world, go) == "Half done"


def _open_schema(page: Any, world: World) -> None:
    page.goto(f"{world.base_url}/records/{world.project}/Deal/schema")
    expect(page.locator("[data-field-row]")).to_have_count(4)


def _row(page: Any, at: int) -> Any:
    return page.locator("[data-field-row]").nth(at)


async def test_leaving_an_edited_schema_asks_first(world: World) -> None:
    await _deal(world, {"title": "Acme"})

    def go(page: Any) -> list[str]:
        asked: list[str] = []
        page.on("dialog", lambda d: (asked.append(d.type), d.accept()))
        _open_schema(page, world)
        page.goto(f"{world.base_url}/records")
        clean = list(asked)
        _open_schema(page, world)
        _row(page, 2).locator('[name="name"]').click()
        page.keyboard.type("x")
        page.goto(f"{world.base_url}/records")
        return [*clean, "|", *asked]

    assert await _run(world, go) == ["|", "beforeunload"]


async def test_a_field_renamed_in_plain_words_keeps_its_values(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme", "amount": 40})

    def go(page: Any) -> str:
        _open_schema(page, world)
        _row(page, 2).locator('[name="name"]').fill("Deal size (EUR)")
        note = _row(page, 2).locator("[data-stored-as]").inner_text()
        page.locator("#schema-save").click()
        expect(page.locator(".toast").last).to_contain_text("Saved type")
        page.locator("#schema-save").click()
        expect(page.locator("#sub")).to_contain_text("version 3")
        return str(note)

    assert await _run(world, go) == "Stored as deal_size_eur"
    assert await _data(world, rid) == {"title": "Acme", "deal_size_eur": 40}


@pytest.mark.parametrize(
    ("choice", "left"),
    [("keep", {"title": "Acme", "amount": 40}), ("delete", {"title": "Acme"})],
)
async def test_removing_a_field_asks_what_happens_to_its_values(
    world: World, choice: str, left: dict[str, Any]
) -> None:
    _, rid = await _deal(world, {"title": "Acme", "amount": 40})

    def go(page: Any) -> str:
        _open_schema(page, world)
        _row(page, 2).locator("[data-remove-field]").click()
        page.locator("#schema-save").click()
        dialog = page.locator("#record-dialog")
        expect(dialog).to_contain_text("Amount")
        said = dialog.inner_text()
        dialog.locator(f'input[name="removed_values"][value="{choice}"]').check()
        page.locator("#confirm-go").click()
        expect(page.locator("#sub")).to_contain_text("version 2")
        return str(said)

    assert "1 record" in await _run(world, go)
    assert await _data(world, rid) == left


async def test_a_schema_changed_meanwhile_is_not_overwritten(world: World) -> None:
    type_id, _ = await _deal(world, {"title": "Acme"})
    agent = RecordTypeDef(
        name="Deal", purpose="deals", fields=(*DEAL.fields, FieldDef("owner", FieldKind.TEXT))
    )
    loop = asyncio.get_running_loop()

    async def agent_edits() -> None:
        with acting_as(AGENT):
            await record_types.edit_type(world.svc, type_id, agent, author="agent")

    def go(page: Any) -> str:
        page.route("**/api/v1/events**", lambda route: route.abort())
        _open_schema(page, world)
        asyncio.run_coroutine_threadsafe(agent_edits(), loop).result(10)
        page.locator("#schema-purpose").fill("Mine")
        page.locator("#schema-save").click()
        expect(page.locator("#schema-msg")).to_contain_text("changed somewhere else")
        return str(page.locator("#schema-purpose").input_value())

    assert await _run(world, go) == "Mine"
    row = await world.svc.cache.records.get_record_type(type_id)
    assert row["version"] == 2 and "owner" in {f["name"] for f in row["schema"]["fields"]}


@pytest.mark.parametrize("width", [620, 820, 1000])
async def test_the_schema_fields_fit_a_tablet(world: World, width: int) -> None:
    await _deal(world, {"title": "Acme"})

    def go(page: Any) -> list[bool]:
        page.set_viewport_size({"width": width, "height": 900})
        _open_schema(page, world)
        return page.evaluate(
            """() => {
              const panel = document.querySelector('#records-body').getBoundingClientRect();
              const doc = document.documentElement;
              return [doc.scrollWidth <= doc.clientWidth,
                [...document.querySelectorAll('[data-field-row] :is(input, select, button)')]
                  .every(e => e.getBoundingClientRect().right <= panel.right)];
            }"""
        )

    assert await _run(world, go) == [True, True]


async def test_a_rows_box_shows_under_the_pointer_and_the_keyboard(world: World) -> None:
    await _deal(world, {"title": "Acme"})

    def go(page: Any) -> list[str]:
        page.goto(f"{world.base_url}/records/{world.project}/Deal")
        box, shade = page.locator("tr[data-id] [data-pick]"), "e => getComputedStyle(e).opacity"
        page.mouse.move(0, 0)
        out = [box.evaluate(shade)]
        page.locator("tr[data-id] td").last.hover()
        out.append(box.evaluate(shade))
        page.mouse.move(0, 0)
        box.focus()
        return [*out, box.evaluate(shade)]

    assert await _run(world, go) == ["0", "1", "1"]


async def test_the_keyboard_stays_in_the_table_when_its_rows_are_redrawn(world: World) -> None:
    await _deal(world, {"title": "Acme"})
    await records.write_record(world.svc, world.project, "Deal", {"title": "Beta"}, author="seed")

    def go(page: Any) -> list[bool]:
        page.goto(f"{world.base_url}/records/{world.project}/Deal")
        page.locator('[data-sort="title"]').focus()
        page.keyboard.press("Enter")
        expect(page.locator('th[aria-sort="ascending"]')).to_have_count(1)
        out = [page.evaluate("document.activeElement.dataset.sort") == "title"]
        page.locator("tr[data-id] [data-pick]").first.focus()
        page.keyboard.press("Space")
        page.locator('[data-rbulk="archive"]').focus()
        page.keyboard.press("Enter")
        expect(page.locator("tr[data-id]")).to_have_count(1)
        return [*out, page.evaluate("!!document.activeElement.closest('tr[data-id]')")]

    assert await _run(world, go) == [True, True]


async def test_the_keyboard_stays_in_the_table_after_setting_a_field(world: World) -> None:
    await _deal(world, {"title": "Acme"})

    def go(page: Any) -> None:
        page.goto(f"{world.base_url}/records/{world.project}/Deal")
        page.locator("tr[data-id] [data-pick]").first.focus()
        page.keyboard.press("Space")
        page.locator('[data-rbulk="set"]').focus()
        page.keyboard.press("Enter")
        page.select_option("#bulk-field", "amount")
        page.fill("#f-amount", "7")
        page.keyboard.press("Enter")
        expect(page.locator("tr[data-id] a:focus")).to_have_count(1)

    await _run(world, go)


@pytest.mark.parametrize("way", ["Escape", "Cancel"])
async def test_leaving_a_typed_project_update_asks_first(world: World, way: str) -> None:
    def leave(page: Any) -> None:
        if way == "Escape":
            page.keyboard.press("Escape")
        else:
            page.locator("#ud-cancel").click()

    def go(page: Any) -> str:
        page.goto(f"{world.base_url}/projects/{world.project}#overview")
        page.locator("#post-update").click()
        page.fill("#ud-body", "Two deals slipped")
        leave(page)
        expect(page.locator("#confirm-dialog")).to_contain_text("Discard your changes?")
        page.locator("#confirm-cancel").click()
        expect(page.locator("#confirm-dialog")).to_have_count(0)
        kept = str(page.locator("#ud-body").input_value())
        leave(page)
        page.locator("#confirm-ok").click()
        expect(page.locator("#update-dialog")).to_be_hidden()
        return kept

    assert await _run(world, go) == "Two deals slipped"


async def test_a_date_no_calendar_has_is_shown_and_can_be_cleared(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme", "closes": "2026-02-30"})

    def go(page: Any) -> str:
        _open_form(page, world, rid)
        shown = str(page.locator("#f-closes").input_value())
        page.locator("#f-closes").fill("")
        page.locator("#record-save").click()
        expect(page.locator("#record-dialog")).to_be_hidden()
        return shown

    assert await _run(world, go) == "2026-02-30"
    assert await _data(world, rid) == {"title": "Acme"}


async def test_a_number_too_large_to_send_is_an_error_not_an_empty_field(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme", "amount": "lots"})

    def go(page: Any) -> None:
        _open_form(page, world, rid)
        page.locator("#f-amount").fill("1e999")
        page.locator("#record-save").click()
        expect(page.locator('[data-error-for="amount"]')).to_contain_text("must be a number")

    await _run(world, go)
    assert (await _data(world, rid))["amount"] == "lots"


async def test_a_save_works_again_after_the_refresh_behind_the_last_one_failed(
    world: World,
) -> None:
    type_id, _ = await _deal(world, {"title": "Acme"})

    def go(page: Any) -> None:
        _open_schema(page, world)

        def refuse_reads(route: Any) -> None:
            route.abort() if route.request.method == "GET" else route.continue_()

        page.route("**/record-types/**", refuse_reads)
        for purpose in ("First", "Second"):
            page.locator("#schema-purpose").fill(purpose)
            with page.expect_response(lambda r: r.request.method == "PATCH") as saved:
                page.locator("#schema-save").click()
            assert saved.value.ok, saved.value.text()
            expect(page.locator("#schema-save")).to_be_enabled()

    await _run(world, go)
    row = await world.svc.cache.records.get_record_type(type_id)
    assert row["version"] == 3


async def test_a_choice_about_removed_values_covers_only_the_edit_it_named(world: World) -> None:
    values = {"title": "Acme", "amount": 40, "closes": "2026-12-01"}
    type_id, rid = await _deal(world, values)

    def go(page: Any) -> None:
        held: list[Any] = []
        _open_schema(page, world)

        def hold_first_edit(route: Any) -> None:
            if route.request.method == "PATCH" and not held:
                held.append(route)
            else:
                route.continue_()

        page.route("**/api/v1/record-types/**", hold_first_edit)
        _row(page, 2).locator("[data-remove-field]").click()
        page.locator("#schema-save").click()
        _row(page, 2).locator("[data-remove-field]").click()
        page.wait_for_timeout(100)
        held[0].continue_()
        page.locator('input[name="removed_values"][value="delete"]').check()
        page.locator("#confirm-go").click()
        expect(page.locator("#sub")).to_contain_text("version 2")
        expect(page.locator("[data-field-row]")).to_have_count(2)

    await _run(world, go)
    assert await _data(world, rid) == {"title": "Acme", "closes": "2026-12-01"}
    row = await world.svc.cache.records.get_record_type(type_id)
    assert [f["name"] for f in row["schema"]["fields"]] == ["title", "stage", "closes"]


async def test_a_redraw_never_takes_the_focus_from_the_search_box(world: World) -> None:
    await _deal(world, {"title": "Acme"})
    await records.write_record(world.svc, world.project, "Deal", {"title": "Beta"}, author="seed")

    def go(page: Any) -> str:
        held: list[Any] = []
        page.route("**/api/v1/events**", lambda route: route.abort())
        page.goto(f"{world.base_url}/records/{world.project}/Deal")
        expect(page.locator("tr[data-id]")).to_have_count(2)
        page.locator("tr[data-id] [data-pick]").first.check(force=True)
        page.route("**/api/v1/records/find", lambda route: held.append(route))
        page.locator('[data-rbulk="archive"]').click()
        for _ in range(50):
            if held:
                break
            page.wait_for_timeout(50)
        page.locator("#rec-q").focus()
        for route in held:
            route.continue_()
        expect(page.locator("tr[data-id]")).to_have_count(1)
        page.wait_for_timeout(100)
        return str(page.evaluate("document.activeElement.id"))

    assert await _run(world, go) == "rec-q"


async def test_a_health_chosen_for_an_update_is_not_dropped_unasked(world: World) -> None:
    def go(page: Any) -> str:
        page.goto(f"{world.base_url}/projects/{world.project}#overview")
        page.locator("#post-update").click()
        page.locator("#ud-health").select_option("at_risk")
        page.locator("#ud-cancel").click()
        expect(page.locator("#confirm-dialog")).to_contain_text("Discard your changes?")
        page.locator("#confirm-cancel").click()
        return str(page.locator("#ud-health").input_value())

    assert await _run(world, go) == "at_risk"


@pytest.mark.parametrize(
    ("typed", "said"), [("2026-02-30", True), ("2026-02-28", False)], ids=["no such day", "a day"]
)
async def test_a_date_inside_a_group_is_checked_like_any_other(
    world: World, typed: str, said: bool
) -> None:
    term = FieldDef(
        "term",
        FieldKind.OBJECT,
        fields=(
            FieldDef("start", FieldKind.DATE),
            FieldDef("end", FieldKind.DATE),
            FieldDef("fee", FieldKind.NUMBER),
        ),
    )
    lease = RecordTypeDef(
        name="Lease",
        purpose="leases",
        fields=(FieldDef("title", FieldKind.TEXT, required=True), term),
    )
    await record_types.define_type(world.svc, world.project, lease, author="seed")
    stored = {"title": "Flat", "term": {"start": "soon", "end": "later", "fee": "lots"}}
    made = await records.write_record(world.svc, world.project, "Lease", stored, author="seed")
    rid = str(made.record["id"])

    def go(page: Any) -> None:
        _open_form(page, world, rid)
        page.locator('[name="term.start"]').fill(typed)
        page.locator("#record-save").click()
        if said:
            expect(page.locator('[data-error-for="term"]')).not_to_have_text("")
        else:
            expect(page.locator("#record-dialog")).to_be_hidden()

    await _run(world, go)
    start = "soon" if said else typed
    assert (await _data(world, rid))["term"] == {"start": start, "end": "later", "fee": "lots"}


async def test_a_dialog_on_its_way_out_no_longer_counts_as_unsaved(world: World) -> None:
    _, rid = await _deal(world, {"title": "Acme"})
    close = """(id) => {
      const dlg = document.getElementById(id), before = NM.unsaved();
      dlg.close();
      return [before, dlg.open, NM.unsaved()];
    }"""

    def go(page: Any) -> list[list[bool]]:
        page.goto(f"{world.base_url}/projects/{world.project}#overview")
        page.locator("#post-update").click()
        page.fill("#ud-body", "Two deals slipped")
        out = [page.evaluate(close, "update-dialog")]
        expect(page.locator("#update-dialog")).to_be_hidden()
        _open_form(page, world, rid)
        page.locator("#f-title").fill("Half done")
        return [*out, page.evaluate(close, "record-dialog")]

    assert await _run(world, go) == [[True, True, False]] * 2


async def test_a_newer_version_seen_after_a_save_is_not_taken_for_the_one_shown(
    world: World,
) -> None:
    type_id, _ = await _deal(world, {"title": "Acme"})
    agent = RecordTypeDef(
        name="Deal", purpose="First", fields=(*DEAL.fields, FieldDef("owner", FieldKind.TEXT))
    )
    loop = asyncio.get_running_loop()

    async def agent_edits() -> None:
        with acting_as(AGENT):
            await record_types.edit_type(world.svc, type_id, agent, author="agent")

    def go(page: Any) -> None:
        page.route("**/api/v1/events**", lambda route: route.abort())
        _open_schema(page, world)
        held: list[Any] = []

        def hold_reads(route: Any) -> None:
            if route.request.method == "GET" and route.request.url.endswith("/record-types/Deal"):
                held.append(route)
            else:
                route.continue_()

        page.route("**/record-types/**", hold_reads)
        page.locator("#schema-purpose").fill("First")
        page.locator("#schema-save").click()
        for _ in range(50):
            if held:
                break
            page.wait_for_timeout(50)
        asyncio.run_coroutine_threadsafe(agent_edits(), loop).result(10)
        held[0].continue_()
        expect(page.locator("#schema-save")).to_be_enabled()
        page.unroute("**/record-types/**")
        page.locator("#schema-purpose").fill("Second")
        page.locator("#schema-save").click()
        expect(page.locator("#schema-msg")).to_contain_text("changed somewhere else")

    await _run(world, go)
    row = await world.svc.cache.records.get_record_type(type_id)
    assert row["version"] == 3 and "owner" in {f["name"] for f in row["schema"]["fields"]}


async def test_values_left_alone_in_a_group_are_sent_back_as_they_were(world: World) -> None:
    terms = FieldDef(
        "terms",
        FieldKind.OBJECT,
        fields=(
            FieldDef("rate", FieldKind.PERCENT),
            FieldDef("fee", FieldKind.NUMBER),
            FieldDef("label", FieldKind.TEXT),
        ),
    )
    loan = RecordTypeDef(
        name="Loan",
        purpose="loans",
        fields=(FieldDef("title", FieldKind.TEXT, required=True), terms),
    )
    await record_types.define_type(world.svc, world.project, loan, author="seed")
    stored = {"title": "Car", "terms": {"rate": "lots", "fee": "007", "label": "old"}}
    made = await records.write_record(world.svc, world.project, "Loan", stored, author="seed")
    rid = str(made.record["id"])

    def go(page: Any) -> str:
        _open_form(page, world, rid)
        shown = str(page.locator('[name="terms.rate"]').input_value())
        page.locator('[name="terms.label"]').fill("new")
        page.locator("#record-save").click()
        expect(page.locator("#record-dialog")).to_be_hidden()
        return shown

    assert await _run(world, go) == "lots"
    assert (await _data(world, rid))["terms"] == {"rate": "lots", "fee": "007", "label": "new"}


async def test_a_word_in_an_empty_percent_field_is_an_error(world: World) -> None:
    rated = RecordTypeDef(
        name="Rated",
        purpose="rates",
        fields=(
            FieldDef("title", FieldKind.TEXT, required=True),
            FieldDef("rate", FieldKind.PERCENT),
        ),
    )
    await record_types.define_type(world.svc, world.project, rated, author="seed")
    made = await records.write_record(
        world.svc, world.project, "Rated", {"title": "A"}, author="seed"
    )
    rid = str(made.record["id"])

    def go(page: Any) -> None:
        _open_form(page, world, rid)
        page.locator("#f-rate").fill("undefined")
        page.locator("#record-save").click()
        expect(page.locator('[data-error-for="rate"]')).to_contain_text("must be a number")

    await _run(world, go)
    assert await _data(world, rid) == {"title": "A"}


async def test_a_session_that_ends_over_an_open_update_offers_sign_in_there(world: World) -> None:
    ended = {"code": "session_required", "message": "Sign in"}

    def go(page: Any) -> list[str]:
        page.goto(f"{world.base_url}/projects/{world.project}#overview")
        page.route("**/updates", lambda route: route.fulfill(status=401, json=ended))
        page.locator("#post-update").click()
        page.fill("#ud-body", "Two deals slipped")
        page.locator("#ud-send").click()
        expect(page.locator("#confirm-dialog")).to_contain_text("Your session ended")
        with page.context.expect_page() as opened:
            page.locator("#confirm-ok").click()
        expect(page.locator("#confirm-dialog")).to_have_count(0)
        assert page.locator("#update-dialog").evaluate("d => d.open")
        return [opened.value.url.split("?")[0], page.locator("#ud-body").input_value()]

    assert await _run(world, go) == [f"{world.base_url}/settings/login", "Two deals slipped"]


async def test_values_added_after_the_question_are_asked_about_before_deleting(
    world: World,
) -> None:
    type_id, _ = await _deal(world, {"title": "Acme", "amount": 5})
    loop = asyncio.get_running_loop()

    async def another() -> None:
        data = {"title": "Beta", "amount": 7}
        await records.write_record(world.svc, world.project, "Deal", data, author="agent")

    def go(page: Any) -> None:
        page.route("**/api/v1/events**", lambda route: route.abort())
        _open_schema(page, world)
        _row(page, 2).locator("[data-remove-field]").click()
        page.locator("#schema-save").click()
        said = page.locator("#removed-said")
        expect(said).to_contain_text("1 record has")
        asyncio.run_coroutine_threadsafe(another(), loop).result(10)
        page.locator('[name="removed_values"][value="delete"]').check()
        page.locator("#confirm-go").click()
        expect(said).to_contain_text("2 records have")
        page.locator("#record-cancel").click()

    await _run(world, go)
    row = await world.svc.cache.records.get_record_type(type_id)
    assert row["version"] == 1


async def test_a_question_over_another_is_named_by_its_own_title(world: World) -> None:
    def go(page: Any) -> None:
        page.goto(f"{world.base_url}/projects/{world.project}#overview")
        page.evaluate(
            """() => ["First", "Second"].forEach((title) => { NM.confirm({ title, ok: "OK" }); })"""
        )
        expect(page.get_by_role("dialog", name="Second")).to_have_count(1)

    await _run(world, go)
