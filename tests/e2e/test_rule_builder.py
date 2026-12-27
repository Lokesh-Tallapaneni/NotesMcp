"""The rule builder automations and webhooks share: joined rules on a record type's own fields."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.e2e.test_automations_settings import Got, _wait_for, receiver, server  # noqa: E402, F401
from tests.e2e.test_connect_wizard import PASSPHRASE, Server  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e

SEED = """async () => {
  const api = NM.server, work = await api.projects.create('Sales');
  const type = (name, fields) =>
    api.records.defineType(work.id, { name: name, purpose: '', fields: fields });
  await type('Company', [{ name: 'name', kind: 'text' }]);
  const deal = await type('Deal', [
    { name: 'name', kind: 'text' },
    { name: 'stage', kind: 'enum', options: ['New', 'Won', 'Lost'] },
    { name: 'amount', kind: 'money', currency: 'EUR' },
    { name: 'share', kind: 'percent' },
    { name: 'signed_on', kind: 'date' },
    { name: 'company', kind: 'reference', target_type: 'Company' }]);
  await api.records.create({ project_id: work.id, type_name: 'Company', values: { name: 'Acme' } });
  return { project: work.id, type: deal.id };
}"""
WRITE = """async ([project, name, amount]) => {
  const add = (values, id) => NM.server.records.create({ project_id: project, type_name: 'Deal',
    record_id: id || null, values: values });
  const made = await add({ name: name, stage: 'New', amount: { amount: amount, currency: 'EUR' } });
  await add({ stage: 'Won' }, made.record.id);
}"""


def _open(pw: Any, server: Server, tab: str, width: int) -> Any:  # noqa: F811
    page = _launch(pw).new_context(viewport={"width": width, "height": 900}).new_page()
    page.goto(f"{server.base_url}/settings/login?next=/settings?tab={tab}")
    page.fill("input[name=passphrase]", PASSPHRASE)
    page.keyboard.press("Enter")
    page.get_by_role("button", name="Add a channel" if tab == "automations" else "New webhook")
    page.locator(".set-title").wait_for()
    return page


def _rb(dialog: Any, key: str) -> Any:
    return dialog.locator(f"[data-rb='{key}']")


def _wide(page: Any) -> bool:
    return bool(
        page.evaluate(
            "[document.documentElement, document.querySelector('dialog[open]')]"
            ".some(e => e && e.scrollWidth > e.clientWidth + 1)"
        )
    )


def _automation(server: Server, base: str, got: Got) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        page = _open(pw, server, "automations", 1280)
        seeded = page.evaluate(SEED)
        page.evaluate(
            "url => NM.server.automations.addChannel({ name: 'Hook', preset: 'generic', url: url,"
            " body: '{\"text\": {{ message | tojson }}}' })",
            base + "/hook",
        )
        page.reload()
        page.get_by_role("button", name="New automation").click()
        dialog = page.locator("#automation-dialog")
        dialog.locator("[name=name]").fill("Big deals won")
        dialog.get_by_label("Task completed").uncheck()
        dialog.get_by_label("Record changed").check()
        _rb(dialog, "type").select_option(label="Deal")
        dialog.get_by_role("button", name="Add a rule").click()
        _rb(dialog, "0.0.field").select_option(label="Stage")
        _rb(dialog, "0.0.op").select_option(label="changed to")
        # A rule without its value is pointed at, not sent.
        dialog.get_by_role("button", name="Save, off").click()
        out["missing"] = dialog.locator("[data-wrong] .rule-wrong").inner_text()
        out["focused"] = page.evaluate("document.activeElement.getAttribute('data-rb')")
        _rb(dialog, "0.0.value").select_option(label="Won")
        dialog.get_by_role("button", name="Add rule").click()
        _rb(dialog, "0.1.field").select_option(label="Amount")
        _rb(dialog, "0.1.op").select_option(label="is more than")
        _rb(dialog, "0.1.value").fill("900")
        out["fields"] = dialog.locator("[data-auto-field^='record.fields.']").count()
        dialog.locator("[name=message]").fill("{{ record.title }} for {{ record.fields.amount }}")
        out["wide"] = _wide(page)
        dialog.get_by_role("button", name="Save, off").click()
        page.locator(".toast-stack", has_text="Saved, off: Big deals won").wait_for()
        card = page.locator("[data-auto]")
        out["card"] = card.inner_text()
        card.get_by_role("button", name="Turn on").click()
        dialog.get_by_role("button", name="Turn on").click()
        page.locator(".toast-stack", has_text="Turned on: Big deals won").wait_for()
        # As text 95 is more than 900; as an amount it is not.
        page.evaluate(WRITE, [seeded["project"], "Small", "95.00"])
        page.evaluate(WRITE, [seeded["project"], "Acme renewal", "1200.00"])
        _wait_for(got, 1)
        out["sent"] = [json.loads(body)["text"] for _, body in got]
        page.context.browser.close()
    return out


async def test_an_automation_on_a_record_types_own_fields_is_built_and_fires(
    server: Server,  # noqa: F811
    receiver: tuple[str, Got],  # noqa: F811
) -> None:
    base, got = receiver
    out = await asyncio.to_thread(_in_browser_thread, lambda: _automation(server, base, got))
    assert out["missing"] == "Give this rule a value." and out["focused"] == "0.0.value"
    assert out["fields"] == 6 and out["wide"] is False
    assert "if Deal stage changed to Won and Deal amount is more than 900 EUR" in str(out["card"])
    assert out["sent"] == ["Acme renewal for 1200.00 EUR"]


def _webhook(server: Server, base: str) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        page = _open(pw, server, "webhooks", 390)
        page.evaluate(SEED)
        page.reload()
        page.get_by_role("button", name="New webhook").click()
        dialog = page.locator("#webhook-dialog")
        out["groups"] = dialog.locator(".auto-group > .meta").all_inner_texts()
        dialog.locator("[name=url]").fill(base + "/hook")
        for box in dialog.locator("[name=events]").all():
            box.uncheck()
        dialog.get_by_label("Record changed").check()
        _rb(dialog, "type").select_option(label="Deal")
        dialog.get_by_role("button", name="Add a rule").click()
        _rb(dialog, "0.0.field").select_option(label="Company")
        _rb(dialog, "0.0.value").select_option(label="Acme")
        dialog.get_by_role("button", name="Add group").click()
        # The keyboard is put on the new rule.
        out["focused"] = page.evaluate("document.activeElement.getAttribute('data-rb')")
        _rb(dialog, "1.0.field").select_option(label="Stage")
        _rb(dialog, "1.0.op").select_option(label="is any of")
        _rb(dialog, "1.0.add").select_option(label="Won")
        _rb(dialog, "1.0.add").select_option(label="Lost")
        _rb(dialog, "match").select_option(label="or")
        out["wide"] = _wide(page)
        dialog.get_by_role("button", name="Add webhook").click()
        page.get_by_label("Signing secret", exact=True).wait_for()
        out["card"] = page.locator("[data-wh]").inner_text()
        out["stored"] = page.evaluate(
            "NM.server.settings.webhooks().then(r => r.items[0].conditions)"
        )
        page.locator("[data-wh-more]").click()
        page.get_by_role("menuitem", name="Edit").click()
        # An event the rules can never meet is refused on the rule that keeps it out.
        dialog.get_by_label("Item created").check()
        _rb(dialog, "match").select_option(label="and")
        dialog.get_by_role("button", name="Save").click()
        dialog.locator("[data-wrong]").wait_for()
        out["refused"] = dialog.locator(".rule-wrong").inner_text()
        page.context.browser.close()
    return out


async def test_a_webhook_uses_the_same_rules_on_a_phone(
    server: Server,  # noqa: F811
    receiver: tuple[str, Got],  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _webhook(server, receiver[0]))
    assert out["groups"] == ["Items", "Comments", "Records"]
    assert out["focused"] == "1.0.field" and out["wide"] is False
    assert "or Deal stage is any of Won, Lost" in str(out["card"])
    assert out["stored"]["match"] == "any"
    assert [g["rules"][0]["op"] for g in out["stored"]["groups"]] == ["is", "any_of"]
    assert "tem.created can never meet this rule" in str(out["refused"])


def _editing(server: Server, base: str) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        page = _open(pw, server, "automations", 1280)
        seeded = page.evaluate(SEED)
        page.evaluate(
            """async ([url, project, type]) => {
              for (let n = 0; n < 101; n++) await NM.server.records.create({ project_id: project,
                type_name: 'Company', values: { name: 'Company ' + n } });
              const made = await NM.server.automations.addChannel({ name: 'Hook',
                preset: 'generic', url: url });
              const save = (name, rules) => NM.server.automations.save({ name: name,
                events: ['item.created', 'record.created'], message: 'x',
                channel_id: made.channel.id, conditions: { match: 'any', groups: rules } });
              await save('Named', [{ rules: [
                { field: 'item.title', op: 'any_of', value: ['Acme, Inc.', 'Globex'] }] },
                { rules: [{ field: 'record.fields.company', record_type: type, op: 'is_empty' }]
              }]);
            }""",
            [base + "/hook", seeded["project"], seeded["type"]],
        )
        page.reload()
        dialog = page.locator("#automation-dialog")
        page.locator("[data-auto-more]").click()
        page.get_by_role("menuitem", name="Edit").click()
        # One value goes and one comes; the title with a comma in it is left whole.
        dialog.get_by_role("button", name="Remove Globex").click()
        _rb(dialog, "0.0.typed").fill("Initech, LLC")
        page.keyboard.press("Enter")
        out["open"] = dialog.evaluate("d => d.open")
        _rb(dialog, "0.0.typed").fill("Umbrella")
        # The first page holds 100 of the 102 companies; the box finds the others.
        _rb(dialog, "1.0.op").select_option(label="is")
        _rb(dialog, "1.0.find").wait_for()
        _rb(dialog, "1.0.find").press_sequentially("Company 100", delay=20)
        dialog.locator("[data-rb='1.0.value'] option", has_text="Company 100").wait_for(
            state="attached"
        )
        out["typing"] = _rb(dialog, "1.0.find").input_value()
        _rb(dialog, "1.0.value").select_option(label="Company 100")
        dialog.get_by_role("button", name="Save").click()
        page.locator(".toast-stack", has_text="Saved: Named").wait_for()
        out["stored"] = page.evaluate(
            "NM.server.automations.list().then(r => r.items[0].conditions.groups)"
        )
        # A preview refused after its editor was closed says nothing in the next one.
        held: list[Any] = []

        def hold(route: Any) -> None:
            # The form also asks for its graph of the last days; only the preview is held.
            if route.request.post_data_json["mode"] == "preview":
                held.append(route)
            else:
                route.continue_()

        page.route("**/automations/try", hold)
        page.locator("[data-auto-more]").click()
        page.get_by_role("menuitem", name="Edit").click()
        dialog.get_by_role("button", name="Preview").click()
        page.evaluate(
            "window.oldPreview = [...document.querySelectorAll('#automation-form button')]"
            ".find(b => b.textContent.trim() === 'Preview')"
        )
        page.wait_for_timeout(200)
        dialog.get_by_role("button", name="Cancel").click()
        page.wait_for_timeout(400)
        page.locator("[data-auto-more]").click()
        page.get_by_role("menuitem", name="Edit").click()
        reason = "conditions.groups[0].rules[0].value: old news"
        held[0].fulfill(
            status=422,
            content_type="application/json",
            body=json.dumps({"code": "validation", "message": reason, "details": {}}),
        )
        # Its handler turns the old button back on, then decides whether its editor is still open.
        for _ in range(100):
            if not page.evaluate("window.oldPreview.disabled"):
                break
            page.wait_for_timeout(50)
        assert not page.evaluate("window.oldPreview.disabled")
        out["marked"] = dialog.locator("[data-wrong]").count()
        page.context.browser.close()
    return out


async def test_editing_keeps_whole_values_finds_any_record_and_ignores_a_late_preview(
    server: Server,  # noqa: F811
    receiver: tuple[str, Got],  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _editing(server, receiver[0]))
    assert out["open"] is True and out["typing"] == "Company 100"
    named, company = (g["rules"][0] for g in out["stored"])
    assert named["value"] == ["Acme, Inc.", "Initech, LLC", "Umbrella"]
    assert company["op"] == "is" and company["value"]
    assert out["marked"] == 0


def _typing(server: Server, base: str) -> dict[str, Any]:  # noqa: F811
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        page = _open(pw, server, "webhooks", 1280)
        page.evaluate(SEED)
        page.reload()
        page.get_by_role("button", name="New webhook").click()
        dialog = page.locator("#webhook-dialog")
        _rb(dialog, "type").select_option(label="Deal")
        held: list[Any] = []
        page.route("**/records/find", lambda route: held.append(route))
        dialog.get_by_role("button", name="Add a rule").click()
        _rb(dialog, "0.0.field").select_option(label="Company")
        dialog.get_by_role("button", name="Add rule").click()
        _rb(dialog, "0.1.field").select_option(label="Name")
        _rb(dialog, "0.1.op").select_option(label="is any of")
        _rb(dialog, "0.1.typed").press_sequentially("Acme, In")
        held[0].continue_()
        dialog.locator("[data-rb='0.0.value'] option", has_text="Acme").wait_for(state="attached")
        page.keyboard.type("c.")
        out["typed"] = _rb(dialog, "0.1.typed").input_value()
        page.context.browser.close()
    return out


async def test_a_half_typed_value_survives_another_rules_lookup(
    server: Server,  # noqa: F811
    receiver: tuple[str, Got],  # noqa: F811
) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _typing(server, receiver[0]))
    assert out["typed"] == "Acme, Inc."
