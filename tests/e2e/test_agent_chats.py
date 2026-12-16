"""The Agents page as chats, driven in a browser with fake runtimes for Planner and Builder."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from os import sep
from pathlib import Path
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.agent_sessions.runtime import TurnError  # noqa: E402
from notesmcp.agent_sessions.supervisor import Supervisor  # noqa: E402
from notesmcp.agents import messaging  # noqa: E402
from notesmcp.services import agent_sessions as sessions_service  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from notesmcp.web.state import wake_registry  # noqa: E402
from tests.agent_sessions.fake_runtime import (  # noqa: E402
    FakeRuntime,
    Script,
    SwitchingRuntime,
    asks_first,
)
from tests.e2e._waits import wait_for_fetched  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e
H = {"X-Requested-With": "NotesMCP"}


def _sent_to(page: Any, live: Any, chat_id: str) -> list[str]:
    """The agents the person's newest post in the chat went to, as stored, by key prefix."""
    view = page.request.get(f"{live.base_url}/api/ui/agent-chats/{chat_id}/view", headers=H)
    assert view.ok, view.text()
    mine = [p for p in view.json()["posts"] if p["mine"]]
    return sorted(r["prefix"] for r in mine[-1]["recipients"])


MASTER = "agent-chats-e2e-key"
WIDE = {"width": 1280, "height": 900}
PHONE = {"width": 390, "height": 844}


@dataclass
class Live:
    base_url: str
    root: Path
    # One script per agent, by its working folder's name.
    scripts: dict[str, Script] = field(default_factory=dict)
    svc: Any = None
    wake: Any = None
    loop: asyncio.AbstractEventLoop | None = None

    def call(self, coro: Any) -> Any:
        """Run ``coro`` on the server's loop from the browser thread."""
        assert self.loop is not None
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(10)


@pytest.fixture
async def live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Live]:
    monkeypatch.setattr(sessions_service, "find_runtime_program", lambda r: f"/bin/{r}")
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", MASTER)
    svc = await _build_aggregator(master_key=MASTER)
    app = create_app(service=svc)
    wake = wake_registry(app)
    assert wake is not None
    scripts: dict[str, Script] = {}

    def runtime(cfg: Any) -> FakeRuntime:
        return FakeRuntime(cfg, scripts.setdefault(cfg.workdir.name, Script()))

    def switching(cfg: Any) -> SwitchingRuntime:
        return SwitchingRuntime(cfg, scripts.setdefault(cfg.workdir.name, Script()))

    sup = Supervisor(
        svc,
        wake=wake,
        mcp_url="http://127.0.0.1:1/mcp",
        state_root=tmp_path / "agents",
        runtimes={
            "claude": runtime,
            "codex": runtime,
            "hermes": lambda cfg: SwitchingRuntime(
                cfg, scripts.setdefault(cfg.workdir.name, Script())
            ),
        },
    )
    app.state.agent_supervisor = sup
    await sup.start()
    try:
        async with LiveServer(app) as server:
            yield Live(
                f"http://{server.authority}",
                tmp_path,
                scripts,
                svc=svc,
                wake=wake,
                loop=asyncio.get_running_loop(),
            )
    finally:
        await sup.stop()


def _agent(page: Any, live: Live, name: str, runtime: str = "claude") -> dict[str, Any]:
    folder = live.root / name.lower()
    folder.mkdir(exist_ok=True)
    made = page.request.post(
        f"{live.base_url}/api/v1/agent-sessions",
        data={"name": name, "runtime": runtime, "workdir": str(folder)},
        headers=H,
    )
    assert made.status == 201, made.text()
    body: dict[str, Any] = made.json()
    return body


def _browse(live: Live, viewport: dict[str, int], run: Callable[[Any], dict[str, Any]]) -> Any:
    def go() -> dict[str, Any]:
        with sync_api.sync_playwright() as pw:
            browser = _launch(pw)
            page = browser.new_context(viewport=viewport).new_page()
            _sign_in(page, live)
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            out = run(page)
            out["errors"] = errors
            browser.close()
        return out

    return asyncio.to_thread(_in_browser_thread, go)


def _sign_in(page: Any, live: Live) -> None:
    """Sign in through the form: with agents on this computer the dashboard asks for it."""
    page.goto(f"{live.base_url}/settings/login")
    page.locator("#passphrase").fill(MASTER)
    page.get_by_role("button", name="Sign in").click()
    page.wait_for_load_state()


def _open_chat(page: Any, title: str) -> Any:
    page.locator(".ac-list [data-chat]", has_text=title).first.click()
    chat = page.locator(".ac-chat")
    expect(chat.locator(".ac-head h2")).to_have_text(title)
    return chat


def _say(chat: Any, text: str) -> None:
    box = chat.get_by_role("textbox", name="Message")
    box.fill(text)
    box.press("Enter")


async def test_send_to_an_agent_and_see_the_answer(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "status?")
        answer = chat.locator(".ac-agent", has_text="re:")
        expect(answer).to_be_visible()
        mine = chat.locator(".ac-mine", has_text="status?")
        expect(mine.locator(".ac-status")).to_contain_text("Answered")
        row = page.locator(".ac-list [data-chat]", has_text="Planner")
        expect(row).to_contain_text("re:")
        return {
            "box": chat.get_by_role("textbox", name="Message").input_value(),
            "url": page.url,
            "author": answer.locator(".ac-meta b").inner_text(),
            "preview": row.inner_text(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["box"] == ""
    assert "?chat=direct%3A" in out["url"]
    assert out["author"] == "Planner"
    assert "re:" in out["preview"]


async def test_an_answer_in_markdown_reads_as_formatted_text(live: Live) -> None:
    answer = "**Done**\n\n| file | state |\n|---|---|\n| app.py | new |\n\n- one\n- two"
    live.scripts["planner"] = Script(behaviour=lambda text, n: answer)

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "make it")
        body = chat.locator(".ac-agent .ac-body")
        expect(body.locator("strong")).to_have_text("Done")
        return {
            "cells": body.locator("table td").all_inner_texts(),
            "items": body.locator("li").all_inner_texts(),
            "text": body.inner_text(),
            "wrap": body.evaluate("el => getComputedStyle(el).whiteSpace"),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["cells"] == ["app.py", "new"]
    assert out["items"] == ["one", "two"]
    assert "**" not in out["text"] and "|---|" not in out["text"]
    assert out["wrap"] == "normal"


async def test_mention_suggestions_and_only_tagged_agent_answers(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner, builder = _agent(page, live, "Planner"), _agent(page, live, "Builder")
        made = page.request.post(
            f"{live.base_url}/api/v1/agent-chats",
            data={
                "name": "Launch",
                "members": [planner["key_prefix"], builder["key_prefix"]],
                "mode": "auto",
            },
            headers=H,
        )
        assert made.status == 201, made.text()
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Launch")
        box = chat.get_by_role("textbox", name="Message")
        box.fill("@Pl")
        options = page.get_by_role("option")
        expect(options.first).to_contain_text("Planner")
        names = page.get_by_role("listbox").inner_text()
        box.press("Enter")
        picked = box.input_value()
        box.press_sequentially("plan it")
        box.press("Enter")
        expect(chat.locator(".ac-agent", has_text="re:")).to_have_count(1)
        return {
            "names": names,
            "picked": picked,
            "answers": chat.locator(".ac-agent .ac-meta b").all_inner_texts(),
            "sent_to": _sent_to(page, live, made.json()["id"]),
            "planner": planner["key_prefix"],
            "tag": chat.locator(".ac-mine .ac-at").first.inner_text(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "Builder" not in out["names"]
    assert out["picked"] == "@Planner "
    assert out["answers"] == ["Planner"]
    # Stored recipients, not worker timing: Builder never had it to answer.
    assert out["sent_to"] == [out["planner"]]
    assert out["tag"] == "@Planner"


async def test_an_agent_picked_from_the_menu_gets_it_after_a_rename(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner, builder = _agent(page, live, "Planner"), _agent(page, live, "Builder")
        made = page.request.post(
            f"{live.base_url}/api/v1/agent-chats",
            data={
                "name": "Launch",
                "members": [planner["key_prefix"], builder["key_prefix"]],
                "mode": "auto",
            },
            headers=H,
        )
        assert made.status == 201, made.text()
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Launch")
        box = chat.get_by_role("textbox", name="Message")
        box.fill("@Pl")
        expect(page.get_by_role("option").first).to_contain_text("Planner")
        box.press("Enter")
        box.press_sequentially("plan it")
        # Renamed while the message is being written: the text no longer names it.
        rename = messaging.register(
            live.svc.cache, prefix=planner["key_prefix"], display_name="Strategist"
        )
        live.call(rename)
        box.press("Enter")
        expect(chat.locator(".ac-agent", has_text="re:")).to_have_count(1)
        sent_to = _sent_to(page, live, made.json()["id"])
        return {"sent_to": sent_to, "planner": planner["key_prefix"]}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["sent_to"] == [out["planner"]]


async def test_an_agent_without_a_role_shows_what_it_says_it_does(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner = _agent(page, live, "Planner")
        said = messaging.register(
            live.svc.cache, prefix=planner["key_prefix"], display_name="Planner",
            about="Plans releases",
        )  # fmt: skip
        live.call(said)
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        card = chat.locator(".ac-head .ac-role")
        return {"text": card.inner_text(), "title": card.get_attribute("title")}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert (out["text"], out["title"]) == ("Plans releases", "In its own words: Plans releases")


async def test_reply_quotes_and_jumps(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "first")
        first_answer = chat.locator(".ac-agent", has_text="re:").first
        expect(first_answer).to_be_visible()
        first_answer.hover()
        first_answer.get_by_role("button", name="Reply to Planner").click()
        bar = chat.locator(".ac-replying")
        expect(bar).to_contain_text("Replying to Planner")
        page.keyboard.press("Escape")
        expect(bar).to_be_hidden()
        first_answer.get_by_role("button", name="Reply to Planner").click()
        _say(chat, "follow up")
        quote = chat.locator(".ac-mine", has_text="follow up").locator(".ac-quote")
        expect(quote).to_contain_text("Planner")
        quote.click()
        expect(first_answer).to_have_class(re.compile("ac-flash"))
        return {"bar_hidden": bar.is_hidden()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["bar_hidden"] is True


async def test_a_deleted_agent_is_not_offered_and_its_chat_says_so(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        builder = _agent(page, live, "Builder")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Builder")
        _say(chat, "hi")
        expect(chat.locator(".ac-log .ac-mine", has_text="hi")).to_be_visible()
        gone = page.request.delete(
            f"{live.base_url}/api/v1/agent-sessions/{builder['id']}", headers=H
        )
        assert gone.status == 204, gone.text()
        # A removed agent's chat moves under Older; open it by its address.
        page.goto(f"{live.base_url}/agents?chat=direct:{builder['key_prefix']}")
        chat = page.locator(".ac-chat")
        expect(chat.locator(".ac-head h2")).to_have_text("Builder")
        box = chat.get_by_role("textbox", name="Message")
        expect(box).to_be_disabled()
        out = {
            "line": chat.locator(".ac-head .ac-title > .meta").inner_text(),
            "placeholder": box.get_attribute("placeholder"),
            "send": chat.get_by_role("button", name="Send").is_disabled(),
            "older_open": page.locator(".ac-older").evaluate("el => el.open"),
        }
        page.get_by_role("button", name="New chat").click()
        dialog = page.locator("#agent-chat-dialog")
        out["offered"] = [" ".join(t.split()) for t in dialog.locator(".ac-pick").all_inner_texts()]
        return out

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["line"] == "Removed"
    assert out["placeholder"] == "Builder was removed and can no longer get messages"
    assert out["send"] is True
    assert out["offered"] == ["Planner"]
    # The open chat's row is shown, even under Older.
    assert out["older_open"] is True


async def test_new_group_chat_dialog(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        _agent(page, live, "Builder")
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-list [data-chat]")).to_have_count(2)
        page.get_by_role("button", name="New chat").click()
        dialog = page.locator("#agent-chat-dialog")
        dialog.get_by_label("Name").fill("Launch")
        dialog.get_by_role("button", name="Start chat").click()
        empty = dialog.locator("#ac-new-err").inner_text()
        dialog.get_by_label("Planner").check()
        dialog.get_by_label("Builder").check()
        dialog.get_by_role("button", name="Start chat").click()
        chat = page.locator(".ac-chat")
        expect(chat.locator(".ac-head h2")).to_have_text("Launch")
        mode = chat.locator("[data-ac-mode-menu]")
        mode.click()
        menu = page.get_by_role("menu", name="Messages between agents")
        choices = menu.get_by_role("menuitemradio").all_inner_texts()
        page.keyboard.press("Escape")
        return {
            "choices": [" ".join(c.split()) for c in choices],
            "chip": mode.inner_text(),
            "empty": empty,
            "toast": page.locator(".toast-stack").inner_text(),
            "members": [" ".join(t.split()) for t in chat.locator(".ac-member").all_inner_texts()],
            "pulse": chat.locator(".ac-member .as-dot").first.evaluate(
                "el => getComputedStyle(el, '::before').animationName"
            ),
            "rows": page.locator(".ac-list [data-chat]").count(),
            "wheres": page.locator(".ac-list .ac-row-where").all_inner_texts(),
            "folder_tip": chat.locator(".ac-member .ac-folder").first.get_attribute("title"),
            "chips": chat.locator(".ac-member").evaluate_all(
                "els => els.map(e => [e.querySelector('.ac-name').textContent,"
                " getComputedStyle(e).backgroundColor])"
            ),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["empty"] == "Pick at least one agent."
    assert "Started: Launch" in out["toast"]
    # The mode is one chip in words; its menu says what each choice does.
    assert out["chip"] == "Messages between agents: Approve each", out
    assert out["choices"] == [
        "Approve each You see each message one agent sends another before it is sent.",
        "Auto Agents' messages to each other go straight through;"
        " after 20 in a row the chat pauses.",
    ], out
    # Each member says in words whether it runs, not only by the colour of its dot.
    assert sorted(out["members"]) == ["Builder builder Running", "Planner planner Running"]
    assert out["pulse"] == "none"
    assert out["rows"] == 3
    # Each row says in words whether its agents run and the full folder they work in: a phone has no
    # hover to read a tooltip, and a dot's colour alone says nothing.
    root = str(live.root)
    assert sorted(w.replace(root, "~") for w in out["wheres"]) == sorted(
        [
            f"Running · ~{sep}builder",
            f"Running · ~{sep}planner",
            f"2 of 2 running · ~{sep}builder, ~{sep}planner",
        ]
    ), out["wheres"]
    assert out["folder_tip"] is not None and out["folder_tip"].endswith(("builder", "planner"))
    # Each agent has its own chip colour, so a glance tells who is who.
    colours = dict(out["chips"])
    assert set(colours) == {"Builder", "Planner"}
    assert colours["Builder"] != colours["Planner"]
    assert "rgba(0, 0, 0, 0)" not in colours.values()


async def test_scrolled_up_new_message_shows_pill_and_page_does_not_move(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "line\n" * 30 + f"re:{n}")

    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        for n, word in enumerate(("one", "two", "three"), start=1):
            _say(chat, word)
            expect(chat.locator(".ac-agent", has_text=f"re:{n}")).to_be_visible()
        log = chat.locator(".ac-log")
        log.evaluate("el => { el.scrollTop = 0; }")
        page.wait_for_timeout(200)
        sent = page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{'direct:' + agent['key_prefix']}/posts",
            data={"body": "four"},
            headers=H,
        )
        assert sent.status == 201, sent.text()
        pill = chat.locator("[data-ac-pill]")
        expect(pill).to_be_visible()
        top = log.evaluate("el => el.scrollTop")
        text = pill.inner_text()
        pill.click()
        expect(pill).to_be_hidden()
        at_end = log.evaluate("el => el.scrollHeight - el.scrollTop - el.clientHeight < 48")
        return {"top": top, "pill": text, "at_end": at_end}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["top"] == 0
    assert out["pill"].endswith("new message") or out["pill"].endswith("new messages")
    assert out["at_end"] is True


async def test_phone_width_list_then_chat_with_back(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        rows = page.locator(".ac-list [data-chat]")
        expect(rows).to_have_count(1)
        chat_hidden_first = page.locator(".ac-chat").is_hidden()
        rows.first.click()
        chat = page.locator(".ac-chat")
        expect(chat.locator(".ac-head h2")).to_have_text("Planner")
        list_hidden = page.locator(".ac-list").is_hidden()
        wide = page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        chat.get_by_role("button", name="All chats").click()
        expect(rows.first).to_be_visible()
        rows.first.click()
        expect(chat.locator(".ac-head h2")).to_be_visible()
        page.go_back()
        expect(rows.first).to_be_visible()
        return {"chat_hidden_first": chat_hidden_first, "list_hidden": list_hidden, "fits": wide}

    out = await _browse(live, PHONE, run)
    assert out["errors"] == []
    assert out == {"chat_hidden_first": True, "list_hidden": True, "fits": True, "errors": []}


async def test_on_a_phone_chats_are_the_page_and_the_rest_is_under_manage(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        tabs = page.get_by_role("tablist", name="Agents page")
        chats_tab = tabs.get_by_role("tab", name="Chats")
        expect(chats_tab).to_have_attribute("aria-selected", "true")
        rules_hidden = page.locator("#agent-rules").is_hidden()
        _open_chat(page, "Planner")
        # The open chat fills the screen: the page itself does not scroll under it.
        page_scrolls = page.evaluate("document.documentElement.scrollHeight - window.innerHeight")
        page.get_by_role("button", name="All chats").click()
        tabs.get_by_role("tab", name="Manage").click()
        expect(page.locator("#agent-rules")).to_be_visible()
        chats_hidden = page.locator("#agent-chats").is_hidden()
        url = page.url
        page.reload()
        expect(tabs.get_by_role("tab", name="Manage")).to_have_attribute("aria-selected", "true")
        return {
            "rules_hidden": rules_hidden,
            "page_scrolls": page_scrolls,
            "chats_hidden": chats_hidden,
            "url": url,
            "manage_after_reload": page.locator("#agent-rules").is_visible(),
        }

    out = await _browse(live, PHONE, run)
    assert out["errors"] == []
    assert out["rules_hidden"] is True and out["chats_hidden"] is True, out
    assert out["page_scrolls"] <= 1, out
    assert out["url"].endswith("/agents?tab=manage"), out
    assert out["manage_after_reload"] is True


async def test_another_device_cannot_add_agents(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        def as_remote(route: Any) -> None:
            answer = route.fetch()
            body = answer.json()
            body["can_manage"] = False
            route.fulfill(response=answer, body=json.dumps(body))

        page.route("**/api/v1/agent-sessions", as_remote)
        page.goto(f"{live.base_url}/agents")
        expect(page.locator("#list .empty")).to_contain_text("No AI tool is connected yet")
        return {
            "new_agent": page.get_by_role("button", name="New agent").count(),
            "chats_hidden": page.locator("#agent-chats").is_hidden(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["new_agent"] == 0
    assert out["chats_hidden"] is True


async def test_no_agents_means_no_chat_panel_and_new_agent_in_the_page(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{live.base_url}/agents")
        empty = page.locator("#list .empty")
        expect(empty).to_contain_text("No AI tool is connected yet")
        hidden = page.locator("#agent-chats").is_hidden()
        empty.get_by_role("button", name="New agent").click()
        dialog = page.locator("#agent-session-dialog")
        folder = live.root / "planner"
        folder.mkdir()
        dialog.get_by_label("Name").fill("Planner")
        placeholder = dialog.get_by_label("Working folder").get_attribute("placeholder")
        # Full access asks for a tick before Create agent works.
        dialog.get_by_role("button", name="Full access").click()
        trust = dialog.get_by_label("I trust it to run any command on this computer")
        expect(trust).to_be_visible()
        create = dialog.get_by_role("button", name="Create agent")
        full_blocked = create.is_disabled()
        warning = dialog.locator("[data-as-mode-note]").get_attribute("class")
        trust.check()
        full_allowed = create.is_enabled()
        dialog.get_by_role("button", name="Read only").click()
        trust_gone = trust.is_hidden()
        dialog.get_by_label("Working folder").fill(str(folder))
        dialog.get_by_label("Role (optional)").fill("Plans the work")
        dialog.get_by_role("button", name="Create agent").click()
        expect(page.locator(".ac-list [data-chat]", has_text="Planner")).to_be_visible()
        chat = _open_chat(page, "Planner")
        return {
            "hidden": hidden,
            "toast": page.locator(".toast-stack").inner_text(),
            "role": chat.locator(".ac-head .ac-role").inner_text(),
            "placeholder": placeholder,
            "full": [full_blocked, full_allowed, trust_gone],
            "warning": warning,
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["hidden"] is True
    assert "Created: Planner" in out["toast"]
    assert out["role"] == "Plans the work"
    # The folder hint is a path on the server's own system.
    assert out["placeholder"] == sessions_service.workdir_example(), out
    assert out["full"] == [True, True, True] and "due-over" in str(out["warning"]), out


async def test_with_agents_this_computer_signs_in_and_comes_back(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        guest = page.context.browser.new_context(viewport=WIDE).new_page()
        guest.goto(f"{live.base_url}/agents")
        note = guest.get_by_role("note").inner_text()
        login_url = guest.url
        guest.locator("#passphrase").fill(MASTER)
        guest.get_by_role("button", name="Sign in").click()
        expect(guest.locator(".ac-list [data-chat]", has_text="Planner")).to_be_visible()
        return {"login": login_url, "note": note, "back": guest.url}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "/settings/login?next=/agents" in out["login"]
    assert "Agents run on this computer" in out["note"]
    assert out["back"].startswith(f"{live.base_url}/agents")


async def test_a_failed_send_keeps_the_picked_agent_for_the_retry(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner, builder = _agent(page, live, "Planner"), _agent(page, live, "Builder")
        page.request.post(
            f"{live.base_url}/api/v1/agent-chats",
            data={"name": "Launch", "members": [planner["key_prefix"], builder["key_prefix"]]},
            headers=H,
        )
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Launch")
        sent: list[Any] = []

        def refuse(route: Any) -> None:
            sent.append(route.request.post_data_json)
            route.fulfill(status=503, content_type="application/json", body="{}")

        page.route("**/posts", refuse)
        box = chat.get_by_role("textbox", name="Message")
        box.fill("@Pl")
        expect(page.get_by_role("option").first).to_contain_text("Planner")
        box.press("Enter")
        box.press_sequentially("plan it")
        box.press("Enter")
        expect(box).to_have_value("@Planner plan it")
        page.unroute("**/posts")
        with page.expect_request("**/posts") as again:
            box.press("Enter")
        return {
            "first": sent[0].get("mentions"),
            "retry": again.value.post_data_json.get("mentions"),
        }

    out = await _browse(live, WIDE, run)
    assert out["first"] and out["retry"] == out["first"]


async def test_a_failed_restore_can_be_tried_again(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "noted")

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "hello")
        expect(chat.locator(".ac-agent", has_text="noted")).to_be_visible()
        page.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Archive").click()
        page.locator("[data-ac-archived] summary").click()
        page.route(
            "**/agent-chats/*",
            lambda route: (
                route.fulfill(status=503, content_type="application/json", body="{}")
                if route.request.method == "PATCH"
                else route.continue_()
            ),
        )
        restore = page.get_by_role("button", name="Restore Planner")
        restore.click()
        expect(restore).to_be_enabled()
        return {}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []


async def test_an_opened_archived_shelf_stays_open_when_the_list_redraws(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "noted")

    def run(page: Any) -> dict[str, Any]:
        planner = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "hello")
        expect(chat.locator(".ac-agent", has_text="noted")).to_be_visible()
        page.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Archive").click()
        shelf = page.locator("[data-ac-archived]")
        expect(shelf).to_contain_text("Planner")
        shelf.locator("summary").click()
        # A change made elsewhere redraws the list while the shelf is open.
        made = page.request.post(
            f"{live.base_url}/api/v1/agent-chats",
            data={"name": "Launch", "members": [planner["key_prefix"]]},
            headers=H,
        )
        assert made.status == 201, made.text()
        expect(page.locator(".ac-list [data-chat]", has_text="Launch")).to_be_visible()
        return {"open": shelf.evaluate("d => d.open")}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["open"] is True


async def test_archiving_the_chat_a_link_opened_does_not_reopen_it(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "noted")

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "hello")
        expect(chat.locator(".ac-agent", has_text="noted")).to_be_visible()
        chat_id = page.locator(".ac-list [data-chat]", has_text="Planner").get_attribute(
            "data-chat"
        )
        page.goto(f"{live.base_url}/agents?chat={chat_id}")
        expect(page.locator(".ac-chat .ac-head h2")).to_have_text("Planner")
        page.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Archive").click()
        expect(page.locator("[data-ac-archived] summary")).to_have_text("Archived (1)")
        page.wait_for_timeout(500)
        return {"head": page.locator(".ac-chat .ac-head h2").count(), "url": page.url}

    out = await _browse(live, WIDE, run)
    assert out["head"] == 0 and "chat=" not in out["url"]


async def test_archive_any_chat_with_undo_and_restore_from_archived(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "noted")

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "hello")
        expect(chat.locator(".ac-agent", has_text="noted")).to_be_visible()

        def archive() -> None:
            page.get_by_role("button", name="More actions for Planner").click()
            page.get_by_role("menuitem", name="Archive").click()

        rows = page.locator(".ac-list [data-chat]", has_text="Planner")
        archive()
        toast = page.locator(".toast.show", has_text="Archived: Planner")
        expect(toast).to_be_visible()
        expect(rows).to_have_count(0)
        shelf = page.locator("[data-ac-archived] summary")
        expect(shelf).to_have_text("Archived (1)")
        toast.get_by_role("button", name="Undo").click()
        expect(rows).to_have_count(1)
        expect(shelf).to_have_count(0)

        _open_chat(page, "Planner")
        archive()
        expect(shelf).to_have_text("Archived (1)")
        shelf.click()
        page.get_by_role("button", name="Restore Planner").click()
        expect(page.locator(".toast.show", has_text="Restored: Planner")).to_be_visible()
        expect(page.locator(".ac-chat .ac-head h2")).to_have_text("Planner")
        return {"rows": rows.count()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["rows"] == 1


async def test_code_blocks_have_a_copy_button_in_answers_and_notes(live: Live) -> None:
    live.scripts["planner"] = Script(
        behaviour=lambda text, n: "Run:\n\n```\nnpm run build\nnpm test\n```"
    )

    def run(page: Any) -> dict[str, Any]:
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "how do I build?")
        block = chat.locator(".ac-agent .md-code")
        expect(block.locator("pre")).to_contain_text("npm test")
        block.hover()
        block.get_by_role("button", name="Copy code").click()
        expect(page.locator(".toast.show", has_text="Copied: npm run build")).to_be_visible()
        copied = page.evaluate("navigator.clipboard.readText()")
        note = page.request.post(
            f"{live.base_url}/api/v1/items",
            data={"title": "Build steps", "body": "```\nmake all\n```"},
            headers=H,
        ).json()
        page.goto(f"{live.base_url}/item/{note['id']}")
        page.locator("#body-view .md-code").hover()
        page.locator("#body-view").get_by_role("button", name="Copy code").click()
        expect(page.locator(".toast.show", has_text="Copied: make all")).to_be_visible()
        return {
            "copied": copied,
            "note": page.evaluate("navigator.clipboard.readText()"),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["copied"] == "npm run build\nnpm test"
    assert out["note"] == "make all"


async def test_an_unread_answer_marks_the_row_until_the_chat_is_opened(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: f"re:{n}")
    live.scripts["builder"] = Script(behaviour=lambda text, n: "built")

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        _agent(page, live, "Builder")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "status?")
        expect(chat.locator(".ac-agent", has_text="re:1")).to_be_visible()
        planner = page.locator(".ac-list [data-chat]", has_text="Planner")
        # Read while it was open: no mark.
        expect(planner).not_to_have_class(re.compile(r"\bunread\b"))
        _open_chat(page, "Builder")
        planner_id = planner.get_attribute("data-chat")
        page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{planner_id}/posts",
            data={"body": "and now?"},
            headers=H,
        )
        expect(planner).to_have_class(re.compile(r"\bunread\b"))
        label = planner.inner_text()
        planner.click()
        expect(planner).not_to_have_class(re.compile(r"\bunread\b"))
        return {
            "label": label,
            "weight": planner.locator(".ac-row-title").evaluate(
                "el => getComputedStyle(el).fontWeight"
            ),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "Unread" in out["label"]
    assert out["weight"] == "500"


def _unread(row: Any) -> bool:
    return "unread" in (row.get_attribute("class") or "").split()


async def test_a_failed_read_mark_is_tried_again_when_the_chat_is_opened(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: f"re:{n}")
    live.scripts["builder"] = Script(behaviour=lambda text, n: "built")

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        _agent(page, live, "Builder")
        page.goto(f"{live.base_url}/agents")
        _open_chat(page, "Builder")
        planner = page.locator(".ac-list [data-chat]", has_text="Planner")
        page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{planner.get_attribute('data-chat')}/posts",
            data={"body": "status?"},
            headers=H,
        )
        expect(planner).to_have_class(re.compile(r"\bunread\b"))
        refused: list[str] = []

        def refuse(route: Any) -> None:
            refused.append(route.request.url)
            route.fulfill(status=503, content_type="application/json", body="{}")

        page.route("**/read", refuse)
        with page.expect_response("**/read"):
            planner.click()
        expect(page.locator(".ac-chat .ac-agent", has_text="re:1")).to_be_visible()
        page.unroute("**/read")
        still = _unread(planner)
        planner.click()
        expect(planner).not_to_have_class(re.compile(r"\bunread\b"))
        return {"refused": len(refused), "still": still}

    out = await _browse(live, WIDE, run)
    assert out["refused"] == 1 and out["still"]


async def test_a_chat_behind_the_phone_search_is_not_marked_read(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: f"re:{n}")

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "status?")
        expect(chat.locator(".ac-agent", has_text="re:1")).to_be_visible()
        chat.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Search this chat").click()
        planner = page.locator(".ac-list [data-chat]", has_text="Planner")
        expect(planner).to_be_visible()
        page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{planner.get_attribute('data-chat')}/posts",
            data={"body": "and now?"},
            headers=H,
        )
        # The answer arrives while the person reads the search box, not the chat.
        expect(planner).to_have_class(re.compile(r"\bunread\b"), timeout=10000)
        planner.click()
        expect(page.locator(".ac-chat .ac-agent", has_text="re:2")).to_be_visible()
        expect(planner).not_to_have_class(re.compile(r"\bunread\b"))
        return {}

    out = await _browse(live, PHONE, run)
    assert out["errors"] == []


@pytest.mark.parametrize("viewport", [WIDE, PHONE], ids=["wide", "phone"])
async def test_tapping_the_folder_copies_its_full_path(live: Live, viewport: Any) -> None:
    def run(page: Any) -> dict[str, Any]:
        page.context.grant_permissions(["clipboard-read", "clipboard-write"])
        made = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        folder = chat.locator(".ac-head").get_by_role("button", name=re.compile("^Copy folder"))
        label = folder.inner_text()
        folder.click()
        expect(page.locator(".toast.show", has_text="Copied: " + made["workdir"])).to_be_visible()
        return {"label": label, "copied": page.evaluate("navigator.clipboard.readText()")}

    out = await _browse(live, viewport, run)
    assert out["errors"] == []
    assert out["label"] == "planner"
    assert out["copied"].endswith("planner") and len(out["copied"]) > len("planner")


async def test_an_answer_after_a_crash_says_it_came_after_a_restart(live: Live) -> None:
    def crash_once(text: str, n: int) -> str:
        if n == 1:
            raise TurnError("crashed", "segfault")
        return "Built it."

    live.scripts["planner"] = Script(behaviour=crash_once)

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "build it")
        answer = chat.locator(".ac-agent", has_text="Built it.")
        expect(answer).to_be_visible(timeout=15000)
        return {"meta": answer.locator(".ac-meta").inner_text()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["meta"].endswith("· answered after a restart")


async def test_an_answer_on_another_page_shows_a_toast_that_opens_the_chat(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "## Done\n\nThe build passes.")

    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        chat_id = "direct:" + agent["key_prefix"]
        page.goto(f"{live.base_url}/today")
        posted = page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{chat_id}/posts",
            data={"body": "build it"},
            headers=H,
        )
        assert posted.ok, posted.text()
        toast = page.locator(".toast", has_text="Planner answered: Done")
        expect(toast).to_be_visible(timeout=15000)
        toast.get_by_role("button", name="Open").click()
        page.wait_for_url(re.compile(r"/agents\?chat="))
        expect(page.locator(".ac-chat .ac-head h2")).to_have_text("Planner")
        return {"url": page.url, "chat": chat_id}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["url"].endswith("/agents?chat=" + out["chat"].replace(":", "%3A"))


@pytest.mark.parametrize("kind", ["note", "task"])
async def test_an_answer_can_be_saved_as_a_note_or_a_task(live: Live, kind: str) -> None:
    answer = "## Release steps\n\n1. Tag it\n2. Push the tag"
    live.scripts["planner"] = Script(behaviour=lambda text, n: answer)

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "how do we release?")
        bubble = chat.locator(".ac-agent", has_text="Push the tag")
        expect(bubble).to_be_visible()
        bubble.hover()
        bubble.get_by_role("button", name="Save answer from Planner").click()
        with page.expect_response(
            lambda r: r.url.endswith("/api/v1/items") and r.request.method == "POST"
        ) as created:
            page.get_by_role("menuitem", name=f"As a {kind}").click()
        made = created.value.json()
        where = "Notes" if kind == "note" else "Inbox"
        toast = page.locator(".toast", has_text=f"Added to {where}: Release steps")
        expect(toast).to_be_visible()
        toast.get_by_role("button", name="Undo").click()
        wait_for_fetched(
            page,
            "id => fetch('/api/v1/items/' + id, {headers: {'X-Requested-With': 'NotesMCP'}})"
            ".then(r => r.json()).then(i => i.item.archived)",
            arg=made["id"],
        )
        return {"item": made}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    item = out["item"]
    assert (item["title"], item["is_task"]) == ("Release steps", kind == "task")
    assert item["body"].startswith(answer)
    footer = "*Saved from a chat with Planner on " + item["created_at"][:10] + ".*"
    assert item["body"].endswith(footer)


async def test_naming_a_note_sends_its_text_and_links_it(live: Live) -> None:
    def behaviour(text: str, n: int) -> str:
        return "read the plan" if "Tag v2 then ship" in text else "no plan here"

    live.scripts["planner"] = Script(behaviour=behaviour)

    def run(page: Any) -> dict[str, Any]:
        note = page.request.post(
            f"{live.base_url}/api/v1/items",
            data={"title": "Release plan", "body": "Tag v2 then ship", "is_task": False},
            headers=H,
        ).json()
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        box = chat.get_by_role("textbox", name="Message")
        placeholder = box.get_attribute("placeholder")
        box.fill("Follow [[Relea")
        listbox = page.get_by_role("listbox", name="Send a note or task")
        expect(listbox.get_by_role("option").first).to_contain_text("Release plan")
        options = listbox.get_by_role("option").all_inner_texts()
        box.press("Enter")
        picked = box.input_value()
        box.press("Enter")
        expect(chat.locator(".ac-agent", has_text="read the plan")).to_be_visible()
        link = chat.locator(".ac-mine a.wikilink")
        return {
            "note": note["id"],
            "placeholder": placeholder,
            "options": options,
            "picked": picked,
            "href": link.get_attribute("href"),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "[[ for a note" in out["placeholder"]
    assert not any("Create note" in o for o in out["options"])
    assert out["picked"] == "Follow [[Release plan]]"
    assert out["href"] == f"/item/{out['note']}"


async def test_brackets_offer_titles_as_they_read_and_never_one_a_link_cannot_carry(
    live: Live,
) -> None:
    # "[[Plan|Q3]]" names a note "Plan" shown as "Q3": picking it could only name the wrong note.
    def run(page: Any) -> dict[str, Any]:
        for title in ("Plan|Q3", "Plan Q4", "**Plan** Q5"):
            page.request.post(
                f"{live.base_url}/api/v1/items", data={"title": title, "is_task": False}, headers=H
            )
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        chat.get_by_role("textbox", name="Message").fill("See [[Plan")
        listbox = page.get_by_role("listbox", name="Send a note or task")
        expect(listbox.get_by_role("option")).to_have_count(2)
        options = listbox.get_by_role("option").all_inner_texts()
        listbox.get_by_role("option", name="Plan Q5").click()
        picked = chat.get_by_role("textbox", name="Message").input_value()
        return {"options": options, "picked": picked}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    # A title with markup is offered and inserted as it reads; the server finds it by that.
    assert sorted(o.split("\n")[0] for o in out["options"]) == ["Plan Q4", "Plan Q5"]
    assert out["picked"] == "See [[Plan Q5]]"


async def test_a_role_is_set_from_the_chat_menu_and_shown_in_a_group(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner, builder = _agent(page, live, "Planner"), _agent(page, live, "Builder")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Builder")
        chat.get_by_role("button", name="More actions for Builder").click()
        page.get_by_role("menuitem", name="Set role").click()
        dialog = page.locator("#agent-chat-dialog")
        box = dialog.get_by_role("textbox", name="Role")
        box.fill("Writes and runs tests")
        dialog.get_by_role("button", name="Save role").click()
        toast = page.locator(".toast", has_text="Role saved: Builder")
        expect(toast).to_be_visible()
        expect(chat.locator(".ac-head .ac-role")).to_have_text("Writes and runs tests")
        chat.get_by_role("button", name="More actions for Builder").click()
        change = page.get_by_role("menuitem", name="Change role").count()
        page.keyboard.press("Escape")
        made = page.request.post(
            f"{live.base_url}/api/v1/agent-chats",
            data={"name": "Launch", "members": [planner["key_prefix"], builder["key_prefix"]]},
            headers=H,
        )
        assert made.status == 201, made.text()
        page.reload()
        group = _open_chat(page, "Launch")
        chip = group.locator(".ac-member", has_text="Builder")
        return {"change": change, "chip": chip.locator(".ac-role").inner_text()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["change"] == 1
    assert out["chip"] == "Writes and runs tests"


async def test_the_runtime_is_switched_from_the_chat_menu(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        chat.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Change runtime").click()
        dialog = page.locator("#agent-chat-dialog")
        picker = dialog.get_by_role("combobox", name="Runtime")
        current = picker.input_value()
        picker.select_option("codex")
        dialog.get_by_role("button", name="Switch runtime").click()
        expect(
            page.locator(".toast", has_text="Runtime changed: Planner now runs on Codex")
        ).to_be_visible()
        expect(dialog).to_be_hidden()
        stored = page.request.get(
            f"{live.base_url}/api/v1/agent-sessions/{planner['id']}", headers=H
        )
        return {"current": current, "runtime": stored.json()["runtime"]}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["current"] == "claude"
    assert out["runtime"] == "codex"


async def test_an_agent_at_its_usage_limit_offers_another_runtime(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner = _agent(page, live, "Planner")
        limited = live.svc.cache.update_managed_agent(planner["id"], state="limited")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        live.call(limited)
        page.reload()
        chat = _open_chat(page, "Planner")
        chat.locator(".ac-head").get_by_role("button", name="Switch runtime").click()
        dialog = page.locator("#agent-chat-dialog")
        expect(dialog.get_by_role("combobox", name="Runtime")).to_be_visible()
        return {"title": dialog.locator("h2").inner_text()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["title"] == "Runtime for Planner"


async def test_search_finds_a_message_and_opens_the_chat_at_it(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "The release is on Friday")
    live.scripts["builder"] = Script(behaviour=lambda text, n: "Release notes are drafted")

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        _agent(page, live, "Builder")
        page.goto(f"{live.base_url}/agents")
        for name in ("Planner", "Builder"):
            chat = _open_chat(page, name)
            _say(chat, "status?")
            expect(chat.locator(".ac-agent")).to_have_count(1)
        search = page.get_by_role("searchbox", name="Search chats")
        search.fill("release")
        hits = page.get_by_role("navigation", name="Search results").locator("[data-ac-hit]")
        expect(hits).to_have_count(2)
        found = hits.all_inner_texts()
        marked = hits.first.locator("mark").inner_text()
        hits.filter(has_text="Planner").click()
        chat = page.locator(".ac-chat")
        expect(chat.locator(".ac-head h2")).to_have_text("Planner")
        flash = chat.locator(".ac-post.ac-flash", has_text="The release is on Friday")
        expect(flash).to_have_count(1)
        flashed = flash.count()
        kept = search.input_value()
        chat.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Search this chat").click()
        scope = page.locator(".ac-search-scope").inner_text()
        search.fill("release")
        expect(hits).to_have_count(1)
        search.press("Escape")
        expect(page.locator(".ac-rows[aria-label='Chats']")).to_be_visible()
        return {
            "found": found,
            "marked": marked,
            "flashed": flashed,
            "kept": kept,
            "scope": scope,
            "cleared": search.input_value(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "Builder" in out["found"][0] and "Release notes are drafted" in out["found"][0]
    assert out["marked"].lower() == "release"
    assert out["flashed"] == 1
    assert out["kept"] == "release"
    assert "Planner" in out["scope"]
    assert out["cleared"] == ""


async def test_a_search_answered_after_its_text_was_cleared_is_ignored(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-rows[aria-label='Chats']")).to_be_visible()
        held: list[Any] = []
        page.route("**/agent-chats/search**", lambda route: held.append(route))
        search = page.get_by_role("searchbox", name="Search chats")
        search.fill("release")
        page.wait_for_function("() => document.querySelector('[data-ac-body][aria-busy]')")
        search.fill("")
        # The cleared box puts the chat list back (and stops dimming it) before the answer comes.
        page.wait_for_function("() => !document.querySelector('[data-ac-body][aria-busy]')")
        rows = page.locator(".ac-rows[aria-label='Chats']")
        expect(rows).to_be_visible()
        held[0].fulfill(status=503, content_type="application/json", body="{}")
        page.wait_for_timeout(300)
        return {"rows": rows.count(), "body": page.locator("[data-ac-body]").inner_text()}

    out = await _browse(live, WIDE, run)
    assert out["rows"] == 1 and "did not run" not in out["body"]


async def test_a_search_hit_far_back_in_a_long_chat_still_opens_at_it(live: Live) -> None:
    async def fill(prefix: str) -> None:
        # More posts than ten pages of 50, the most the page used to read back.
        for n in range(560):
            body = "the lighthouse keeper" if n == 0 else f"filler {n}"
            await messaging.send_post(
                live.svc.cache, live.wake, from_prefix=prefix,
                to_prefixes=[messaging.LOOPBACK_PREFIX], body=body,
            )  # fmt: skip

    def run(page: Any) -> dict[str, Any]:
        live.call(fill(_agent(page, live, "Planner")["key_prefix"]))
        page.goto(f"{live.base_url}/agents")
        page.get_by_role("searchbox", name="Search chats").fill("lighthouse")
        hits = page.get_by_role("navigation", name="Search results").locator("[data-ac-hit]")
        expect(hits).to_have_count(1)
        hits.first.click()
        flash = page.locator(".ac-chat .ac-post", has_text="the lighthouse keeper")
        expect(flash).to_be_visible()
        return {"toasts": page.locator(".toast").all_inner_texts()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert not any("no longer" in t for t in out["toasts"])


async def test_a_chat_downloads_as_markdown_from_its_menu(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "Plan the launch")
        expect(chat.locator(".ac-agent")).to_have_count(1)
        chat.get_by_role("button", name="More actions for Planner").click()
        with page.expect_download() as got:
            page.get_by_role("menuitem", name="Export as Markdown").click()
        download = got.value
        text = Path(download.path()).read_text(encoding="utf-8")
        return {"name": download.suggested_filename, "text": text}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["name"].startswith("chat-planner-") and out["name"].endswith(".md")
    assert out["text"].startswith("# Planner\n")
    assert "Plan the launch" in out["text"]


async def test_an_answer_says_how_long_it_took(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "Plan the launch")
        took = chat.locator(".ac-agent .ac-took")
        expect(took).to_have_count(1)
        return {"took": took.inner_text(), "mine": chat.locator(".ac-mine .ac-took").count()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert re.fullmatch(r"Took \d+:\d\d", out["took"]), out["took"]
    assert out["mine"] == 0


async def test_a_group_is_paused_from_its_menu_and_resumed(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner, builder = _agent(page, live, "Planner"), _agent(page, live, "Builder")
        made = page.request.post(
            f"{live.base_url}/api/v1/agent-chats",
            data={"name": "Launch", "members": [planner["key_prefix"], builder["key_prefix"]]},
            headers=H,
        )
        assert made.status == 201, made.text()
        page.goto(f"{live.base_url}/agents")
        group = _open_chat(page, "Launch")
        group.get_by_role("button", name="More actions for Launch").click()
        page.get_by_role("menuitem", name="Pause").click()
        expect(page.locator(".toast", has_text="Paused: Launch")).to_be_visible()
        note = group.locator(".ac-paused")
        expect(note).to_contain_text("Paused by you")
        group.get_by_role("button", name="More actions for Launch").click()
        pause_again = page.get_by_role("menuitem", name="Pause").count()
        page.keyboard.press("Escape")
        group.get_by_role("button", name="Resume").click()
        expect(page.locator(".toast", has_text="Resumed: Launch")).to_be_visible()
        expect(note).to_have_count(0)
        return {"pause_again": pause_again}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["pause_again"] == 0


@pytest.mark.parametrize("viewport", [WIDE, PHONE], ids=["wide", "phone"])
async def test_permissions_and_model_change_under_the_message_box(
    live: Live, viewport: dict[str, int]
) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner", runtime="hermes")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        tools = chat.locator(".ac-tools")
        expect(tools.locator("[data-ac-tool=model]")).to_have_text("Default model")
        tools.locator("[data-ac-tool=mode]").click()
        menu = page.get_by_role("menu", name="Permissions for Planner")
        read_only = " ".join(menu.locator("[aria-checked=true]").inner_text().split())
        page.keyboard.press("Escape")
        tools.locator("[data-ac-tool=model]").click()
        page.get_by_role("menu", name="Model for Planner").get_by_text("Deep").click()
        expect(page.locator(".toast-stack")).to_contain_text("Model changed for Planner: Deep")
        expect(tools.locator("[data-ac-tool=model]")).to_have_text("Deep")
        tools.locator("[data-ac-tool=mode]").click()
        page.get_by_role("menu", name="Permissions for Planner").get_by_text("Full access").click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("Give Planner full access?")
        dialog.get_by_role("button", name="Give full access").click()
        expect(page.locator(".toast-stack")).to_contain_text(
            "Permissions changed for Planner: Full access"
        )
        expect(tools.locator("[data-ac-tool=mode][data-risk]")).to_have_text("Full access")
        box = tools.bounding_box()
        return {"read_only": read_only, "tools_h": box["height"] if box else 0}

    out = await _browse(live, viewport, run)
    assert out["errors"] == []
    assert out["read_only"].startswith("Read only It reads files and answers")
    assert "Hermes Agent runs commands and code without asking" in out["read_only"]
    assert 0 < out["tools_h"] < 48
    script = live.scripts["planner"]
    assert script.switches == [("read-only", "deep"), ("full", "deep")]
    assert len(script.configs) == 1


@pytest.mark.parametrize("viewport", [WIDE, PHONE], ids=["wide", "phone"])
async def test_ask_me_puts_a_tool_call_to_you_in_the_answer(
    live: Live, viewport: dict[str, int]
) -> None:
    script = live.scripts["planner"] = Script()
    script.behaviour = asks_first(script)

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner", runtime="hermes")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        tools = chat.locator(".ac-tools")
        tools.locator("[data-ac-tool=mode]").click()
        page.get_by_role("menu", name="Permissions for Planner").get_by_text("Ask me").click()
        expect(page.locator(".toast-stack")).to_contain_text(
            "Permissions changed for Planner: Ask me"
        )
        _say(chat, "run the tests")
        ask = chat.get_by_role("group", name="Planner asks to use a tool")
        expect(ask).to_contain_text("Planner asks to: Run npm test")
        expect(ask.locator(".ac-ask-detail")).to_have_text("npm test")
        if viewport is WIDE:
            # The list beside the chat says it waits on you, like a message to approve.
            row = page.locator(".ac-row", has_text="Planner asks to: Run npm test")
            expect(row.locator(".ac-badge")).to_have_text("Asks you")
        allow = ask.get_by_role("button", name="Allow")
        box = allow.bounding_box()
        allow.click()
        expect(page.locator(".toast-stack")).to_contain_text("Allowed: Run npm test")
        expect(chat.locator(".ac-ask")).to_have_count(0)
        expect(chat.locator(".ac-log")).to_contain_text("allowed")
        _say(chat, "again")
        chat.get_by_role("group", name="Planner asks to use a tool").get_by_role(
            "button", name="Deny"
        ).click()
        expect(page.locator(".toast-stack")).to_contain_text("Denied: Run npm test")
        expect(chat.locator(".ac-log")).to_contain_text("denied:")
        return {"allow_h": box["height"] if box else 0, "allow_w": box["width"] if box else 0}

    out = await _browse(live, viewport, run)
    assert out["errors"] == []
    assert out["allow_h"] >= 24 and out["allow_w"] >= 24
