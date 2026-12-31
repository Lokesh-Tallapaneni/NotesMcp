"""The Agents page as chats, driven in a browser with fake runtimes for Planner and Builder."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from os import getpid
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
    sup: Any = None
    loop: asyncio.AbstractEventLoop | None = None

    def call(self, coro: Any, timeout: float = 10) -> Any:
        """Run ``coro`` on the server's loop from the browser thread."""
        assert self.loop is not None
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)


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
                sup=sup,
                loop=asyncio.get_running_loop(),
            )
    finally:
        await sup.stop()


def _agent(page: Any, live: Live, name: str, runtime: str = "claude") -> dict[str, Any]:
    folder = live.root / name.lower()
    folder.mkdir(exist_ok=True)
    made = page.request.post(
        f"{live.base_url}/api/v1/agents",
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


def _card(page: Any, kind: str, title: str) -> Any:
    """An agent's or group's card by its exact name (a group's card also lists its members)."""
    name = page.locator(".ac-row-title", has_text=re.compile(rf"^{re.escape(title)}$"))
    return page.locator(f".ac-list [data-dir-{kind}]").filter(has=name)


def _show_row(page: Any, title: str) -> Any:
    """The conversations of the agent or group named ``title``, or the chat row named ``title``
    (a chat between two agents), opening the page it is on first.

    The list starts on Agents or Groups; an agent's or a group's conversations are one tap in."""
    tabs = page.locator(".ac-list [data-dir-tab]")
    expect(tabs.first.or_(page.locator(".ac-list [data-dir-back]"))).to_be_visible()
    expect(page.locator(".ac-list [aria-busy='true']")).to_have_count(0)
    on_page = _conversations(page)
    heading = page.locator(".ac-list .ac-dir-title")
    if heading.count() and heading.inner_text() == title:
        return on_page
    named = page.locator(".ac-list [data-chat]", has_text=title)
    if named.count():
        return named
    if page.locator(".ac-list [data-dir-back]").count():
        page.locator(".ac-list [data-dir-back]").click()
    agent = _card(page, "agent", title)
    if agent.count():
        agent.click()
        expect(heading).to_have_text(title)
        _settled(page)
        return on_page
    page.locator('.ac-list [data-dir-tab="groups"]').click()
    group = _card(page, "group", title)
    if group.count():
        group.click()
        expect(heading).to_have_text(title)
        _settled(page)
        return on_page
    # A chat between two agents ("Builder and Reviewer") is on each one's page.
    page.locator('.ac-list [data-dir-tab="agents"]').click()
    _card(page, "agent", title.split(" and ")[0]).click()
    expect(named.first).to_be_visible()
    return named


def _settled(page: Any) -> None:
    """Waits until a page that slid in has stopped: a click on a moving row scrolls the window."""
    expect(page.locator(".ac-list .swap-l, .ac-list .swap-r")).to_have_count(0)


def _conversations(page: Any) -> Any:
    """The conversation rows of the agent's or group's page the list shows."""
    return page.locator(".ac-list nav[aria-label='Conversations'] [data-chat]")


def _chat_id(page: Any, live: Live, title: str) -> str:
    """A chat's id by its title, from the server: its row may be behind another agent's card."""
    lists = page.request.get(f"{live.base_url}/api/ui/agent-chats/list", headers=H).json()
    return next(c["id"] for c in lists["recent"] + lists["older"] if c["title"] == title)


def _back_to_cards(page: Any) -> None:
    back = page.locator(".ac-list [data-dir-back]")
    if back.count():
        back.click()


def _open_chat(page: Any, title: str) -> Any:
    _show_row(page, title).first.click()
    chat = page.locator(".ac-chat")
    expect(chat.locator(".ac-head h2")).to_have_text(title)
    return chat


def _count_fetches(page: Any) -> None:
    """Count the page's requests in flight and note when the last one ended."""
    page.evaluate(
        """() => {
          window.inFlight = 0; window.lastFetched = performance.now();
          const real = window.fetch;
          window.fetch = (...args) => {
            window.inFlight++;
            return real(...args).finally(() => {
              window.inFlight--; window.lastFetched = performance.now();
            });
          };
        }"""
    )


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
        row = _conversations(page)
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


async def test_a_running_conversation_shows_its_cpu_and_memory_live(live: Live) -> None:
    # The fake agent's process is this test's own, so there is something real to measure.
    live.scripts["planner"] = Script(behaviour=lambda text, n: "ok", pid=getpid())

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        _count_fetches(page)
        chat = _open_chat(page, "Planner")
        _say(chat, "hi")
        expect(chat.locator(".ac-agent", has_text="ok")).to_be_visible()
        row = _conversations(page)
        expect(row).to_contain_text("Running")
        usage = row.locator("[data-usage]")
        expect(usage).to_have_text(re.compile(r"^CPU \d+% · \d+(\.\d)? [MG]B$"), timeout=15000)
        # The turn's last events (status, idle, read) each reload the list once; under load that
        # reload can land after the mark, so wait until it has.
        page.wait_for_function(
            "() => window.inFlight === 0 && performance.now() - window.lastFetched > 500"
        )
        # Readings come every two seconds and change the number in place: the row stays the same.
        page.evaluate("() => { window.heard = 0; NM.onLive('agent_usage', () => window.heard++); }")
        row.evaluate("el => { el.dataset.kept = '1'; }")
        page.wait_for_function("() => window.heard >= 2", timeout=10000)
        return {"kept": row.get_attribute("data-kept"), "text": usage.inner_text()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["kept"] == "1"
    assert out["text"].startswith("CPU ")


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
            f"{live.base_url}/api/v1/agent-groups",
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
            "sent_to": _sent_to(page, live, made.json()["chat"]["id"]),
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
            f"{live.base_url}/api/v1/agent-groups",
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
        sent_to = _sent_to(page, live, made.json()["chat"]["id"])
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
        gone = page.request.delete(f"{live.base_url}/api/v1/agents/{builder['id']}", headers=H)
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
        page.locator('.ac-list [data-dir-tab="groups"]').click()
        page.get_by_role("button", name="New group").click()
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
        expect(page.locator(".ac-list [data-dir-agent]")).to_have_count(2)
        page.locator('.ac-list [data-dir-tab="groups"]').click()
        page.get_by_role("button", name="New group").click()
        dialog = page.locator("#agent-chat-dialog")
        dialog.get_by_label("Name").fill("Launch")
        dialog.get_by_role("button", name="Make group").click()
        empty = dialog.locator("#ac-new-err").inner_text()
        dialog.get_by_label("Planner").check()
        dialog.get_by_label("Builder").check()
        dialog.get_by_role("button", name="Make group").click()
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
            "card": _card(page, "group", "Launch").get_attribute("aria-current"),
            "wheres": _card(page, "group", "Launch").locator(".ac-row-where").all_inner_texts(),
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
        " after 20 in a row the conversation pauses.",
    ], out
    # Each member says in words whether it runs, not only by the colour of its dot.
    assert sorted(out["members"]) == ["Builder builder Running", "Planner planner Running"]
    assert out["pulse"] == "none"
    # The new group's card is marked beside its first conversation, and names its members once.
    assert out["card"] == "true"
    assert len(out["wheres"]) == 1 and "1 conversation" in out["wheres"][0], out["wheres"]
    assert sorted(out["wheres"][0].split(" · ")[0].split(", ")) == ["Builder", "Planner"]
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


async def test_messages_read_back_stay_when_a_new_one_arrives(live: Live) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: f"re:{n}")

    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        chat_id = "direct:" + agent["key_prefix"]
        for n in range(1, 61):
            sent = page.request.post(
                f"{live.base_url}/api/v1/agent-chats/{chat_id}/posts",
                data={"body": f"ask {n}"},
                headers=H,
            )
            assert sent.status == 201, sent.text()
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        expect(chat.locator(".ac-mine", has_text="ask 60")).to_be_visible(timeout=20000)
        # Read back to the first message, a page at a time.
        first = chat.locator(".ac-mine", has_text=re.compile(r"ask 1(?!\d)")).first
        for _ in range(4):
            if first.count():
                break
            chat.locator("[data-ac-older]").click()
            page.wait_for_timeout(400)
        expect(first).to_be_attached()
        shown = chat.locator(".ac-post").count()
        chat.locator(".ac-log").evaluate("el => { el.scrollTop = 0; }")
        page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{chat_id}/posts",
            data={"body": "ask 61"},
            headers=H,
        )
        expect(chat.locator("[data-ac-pill]")).to_be_visible()
        return {
            "shown_before": shown,
            "shown_after": chat.locator(".ac-post").count(),
            "first_kept": first.count(),
            "top": chat.locator(".ac-log").evaluate("el => el.scrollTop"),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["shown_before"] > 50, out
    # The earlier page stays, the new message is added, and the reader is not moved.
    assert out["first_kept"] == 1 and out["shown_after"] > out["shown_before"], out
    assert out["top"] == 0, out


async def test_phone_width_list_then_chat_with_back(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        rows = page.locator(".ac-list [data-chat]")
        chat_hidden_first = page.locator(".ac-chat").is_hidden()
        # The agent's card first, then its one conversation; back returns to that conversation list.
        _card(page, "agent", "Planner").click()
        expect(rows).to_have_count(1)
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
        chats_tab = tabs.get_by_role("tab", name="Conversations")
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
        expect(page.locator("#agent-rules")).to_be_visible()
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


@pytest.mark.parametrize("size", [WIDE, PHONE])
async def test_the_working_folder_is_picked_from_the_servers_folders(live: Live, size: Any) -> None:
    (live.root / "work" / "app").mkdir(parents=True)

    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{live.base_url}/agents")
        page.locator("#list .empty").get_by_role("button", name="New agent").click()
        dialog = page.locator("#agent-session-dialog")
        dialog.get_by_role("button", name="Browse folders").click()
        box = dialog.locator("#as-folders")
        use = box.get_by_role("button", name="Use this folder")
        expect(use).to_be_disabled()  # it opens at the home folder
        page.evaluate(
            "p => document.querySelector('[data-as-open]').setAttribute('data-as-open', p)",
            str(live.root / "work"),
        )
        box.locator("[data-as-open]").first.click()
        box.get_by_role("button", name="app", exact=True).click()
        expect(box.locator(".as-folder-path")).to_contain_text("app")
        wide = dialog.evaluate("d => d.scrollWidth - d.clientWidth")
        use.click()
        expect(box).to_be_hidden()
        return {"picked": dialog.get_by_label("Working folder").input_value(), "wide": wide}

    out = await _browse(live, size, run)
    assert out["errors"] == []
    assert out["picked"] == str((live.root / "work" / "app").resolve())
    assert out["wide"] <= 1


async def test_a_signed_in_person_elsewhere_is_warned_before_full_access(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        sent: list[dict[str, Any]] = []

        def as_remote(route: Any) -> None:
            if route.request.method == "POST":  # only what is sent matters: no agent is made
                sent.append(route.request.post_data_json)
                route.abort()
                return
            answer = route.fetch()
            body = answer.json()
            body["can_manage"] = False
            body["full_here"] = True
            route.fulfill(response=answer, body=json.dumps(body))

        page.route("**/api/v1/agents", as_remote)
        page.goto(f"{live.base_url}/agents")
        page.locator("#list .empty").get_by_role("button", name="New agent").click()
        dialog = page.locator("#agent-session-dialog")
        dialog.get_by_role("button", name="Full access").click()
        create = dialog.get_by_role("button", name="Create agent")
        before = create.is_disabled()
        note = dialog.locator("[data-as-mode-note]").inner_text()
        dialog.get_by_label("I trust it to run any command on the server's computer").check()
        after = create.is_disabled()
        dialog.locator("[name=name]").fill("Elsewhere")
        dialog.locator("[name=workdir]").fill("/srv/work")
        create.click()
        page.wait_for_function("() => document.getElementById('as-form-err').textContent")
        return {"before": before, "note": note, "after": after, "sent": sent}

    out = await _browse(live, WIDE, run)
    assert [b["runs_unasked_ok"] for b in out["sent"]] == [True]
    assert out["note"].startswith("Warning: it may run any command on the server's computer")
    assert (out["before"], out["after"]) == (True, False)


async def test_a_runtime_that_never_asks_is_warned_about_in_every_mode(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{live.base_url}/agents")
        page.locator("#list .empty").get_by_role("button", name="New agent").click()
        dialog = page.locator("#agent-session-dialog")
        create = dialog.get_by_role("button", name="Create agent")
        tick = dialog.locator("[name=full_ok]")
        claude = (create.is_enabled(), tick.is_visible())
        dialog.get_by_label("Runtime").select_option("codex")
        note = dialog.locator("[data-as-mode-note]").inner_text()
        codex = (create.is_enabled(), tick.is_visible())
        tick.check()
        ticked = create.is_enabled()
        dialog.get_by_label("Runtime").select_option("claude")
        back = (create.is_enabled(), tick.is_visible())
        return {"claude": claude, "note": note, "codex": codex, "ticked": ticked, "back": back}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["claude"] == out["back"] == (True, False)
    assert out["codex"] == (False, True) and out["ticked"] is True
    assert "Codex runs commands on this computer without asking" in out["note"]


async def test_another_device_without_the_right_sees_full_access_switched_off(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        def as_remote(route: Any) -> None:
            answer = route.fetch()
            body = answer.json()
            body["can_manage"] = False
            body["full_here"] = False
            route.fulfill(response=answer, body=json.dumps(body))

        page.route("**/api/v1/agents", as_remote)
        page.goto(f"{live.base_url}/agents")
        empty = page.locator("#list .empty")
        expect(empty).to_contain_text("No AI tools connected")
        empty.get_by_role("button", name="New agent").click()
        dialog = page.locator("#agent-session-dialog")
        expect(dialog).to_be_visible()
        return {
            "full_disabled": dialog.get_by_role("button", name="Full access").is_disabled(),
            "why": dialog.inner_text(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["full_disabled"] is True
    assert "can be given only on the server's computer" in out["why"]


async def test_no_agents_means_no_chat_panel_and_new_agent_in_the_page(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        page.goto(f"{live.base_url}/agents")
        empty = page.locator("#list .empty")
        expect(empty).to_contain_text("No AI tools connected")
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
        expect(_card(page, "agent", "Planner")).to_be_visible()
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
        expect(_card(guest, "agent", "Planner")).to_be_visible()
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
            f"{live.base_url}/api/v1/agent-groups",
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
            f"{live.base_url}/api/v1/agents/{planner['id']}/conversations",
            data={"title": "Launch", "start": "fresh"},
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
        chat_id = _conversations(page).first.get_attribute("data-chat")
        page.goto(f"{live.base_url}/agents?chat={chat_id}")
        expect(page.locator(".ac-chat .ac-head h2")).to_have_text("Planner")
        page.get_by_role("button", name="More actions for Planner").click()
        page.get_by_role("menuitem", name="Archive").click()
        # A link opens the chat beside the cards; the archived one is on its agent's page.
        _card(page, "agent", "Planner").click()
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

        rows = _conversations(page)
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
        expect(rows).to_have_count(1)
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
        # Windows keeps clipboard text with its own line endings.
        copied = page.evaluate("navigator.clipboard.readText()").replace("\r\n", "\n")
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
        planner = _conversations(page)
        # Read while it was open: no mark.
        expect(planner).not_to_have_class(re.compile(r"\bunread\b"))
        _open_chat(page, "Builder")
        page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{_chat_id(page, live, 'Planner')}/posts",
            data={"body": "and now?"},
            headers=H,
        )
        # Behind Builder's page the mark shows on Planner's card, then on the conversation.
        _back_to_cards(page)
        card = _card(page, "agent", "Planner")
        expect(card).to_have_class(re.compile(r"\bunread\b"))
        card_label = card.inner_text()
        card.click()
        expect(planner).to_have_class(re.compile(r"\bunread\b"))
        label = planner.inner_text()
        planner.click()
        expect(planner).not_to_have_class(re.compile(r"\bunread\b"))
        return {
            "card": card_label,
            "label": label,
            "weight": planner.locator(".ac-row-title").evaluate(
                "el => getComputedStyle(el).fontWeight"
            ),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "Unread" in out["label"] and "Unread" in out["card"]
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
        planner = _conversations(page)
        page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{_chat_id(page, live, 'Planner')}/posts",
            data={"body": "status?"},
            headers=H,
        )
        _back_to_cards(page)
        _card(page, "agent", "Planner").click()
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
        page.get_by_role("menuitem", name="Search this conversation").click()
        planner = _conversations(page).first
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
    footer = "*Saved from a conversation with Planner on " + item["created_at"][:10] + ".*"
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
            f"{live.base_url}/api/v1/agent-groups",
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
        stored = page.request.get(f"{live.base_url}/api/v1/agents/{planner['id']}", headers=H)
        return {"current": current, "runtime": stored.json()["runtime"]}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["current"] == "claude"
    assert out["runtime"] == "codex"


async def test_an_agent_at_its_usage_limit_offers_another_runtime(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        planner = _agent(page, live, "Planner")
        limited = live.svc.cache.agents.update_managed_agent(planner["id"], state="limited")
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
        # From the cards the search looks in every agent's conversations.
        _back_to_cards(page)
        search = page.locator(".ac-list [data-ac-search]")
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
        page.get_by_role("menuitem", name="Search this conversation").click()
        scope = page.locator(".ac-search-scope").inner_text()
        search.fill("release")
        expect(hits).to_have_count(1)
        search.press("Escape")
        back = page.locator(".ac-list [data-dir-back], .ac-list [data-dir-tab]")
        expect(back.first).to_be_visible()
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
        # A wide screen opens the newest chat beside the list, which stays on the cards.
        rows = _card(page, "agent", "Planner")
        expect(rows).to_be_visible()
        held: list[Any] = []
        page.route("**/agent-chats/search**", lambda route: held.append(route))
        search = page.locator(".ac-list [data-ac-search]")
        search.fill("release")
        page.wait_for_function("() => document.querySelector('[data-ac-body][aria-busy]')")
        search.fill("")
        # The cleared box puts the list back (and stops dimming it) before the answer comes.
        page.wait_for_function("() => !document.querySelector('[data-ac-body][aria-busy]')")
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
        live.call(fill(_agent(page, live, "Planner")["key_prefix"]), timeout=60)
        page.goto(f"{live.base_url}/agents")
        page.locator(".ac-list [data-ac-search]").fill("lighthouse")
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
            f"{live.base_url}/api/v1/agent-groups",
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
            # The row beside the chat says it waits on you, like a message to approve.
            expect(_conversations(page).first.locator(".ac-badge")).to_have_text("Asks you")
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


async def test_the_list_keeps_its_tabs_beside_an_open_chat_and_each_tab_adds_its_own(
    live: Live,
) -> None:
    live.scripts["planner"] = Script(behaviour=lambda text, n: "Drafting the release notes")

    def run(page: Any) -> dict[str, Any]:
        planner = _agent(page, live, "Planner")
        builder = _agent(page, live, "Builder")
        made = page.request.post(
            f"{live.base_url}/api/v1/agent-groups",
            data={"name": "Launch", "members": [planner["key_prefix"], builder["key_prefix"]]},
            headers=H,
        )
        assert made.status == 201, made.text()
        page.goto(f"{live.base_url}/agents")
        tabs = page.locator(".ac-list [data-dir-tab]")
        expect(tabs).to_have_count(3)
        # The newest chat opens beside the list; the list stays on the cards and leads to it.
        expect(page.locator(".ac-chat .ac-head h2")).to_be_visible()
        search = page.locator(".ac-list [data-ac-search]")
        out: dict[str, Any] = {
            "tabs": [" ".join(t.split()) for t in tabs.all_inner_texts()],
            "open_line": page.locator(".ac-open-line").count(),
            "agents_add": page.locator(".ac-dir-add").inner_text(),
            "agents_search": search.get_attribute("placeholder"),
        }
        page.locator('.ac-list [data-dir-tab="groups"]').click()
        expect(_card(page, "group", "Launch")).to_be_visible()
        out["groups_add"] = page.locator(".ac-dir-add").inner_text()
        out["groups_search"] = search.get_attribute("placeholder")
        page.screenshot(path=str(live.root / "agents-groups-wide.png"))
        page.locator('.ac-list [data-dir-tab="agents"]').click()
        _card(page, "agent", "Planner").click()
        expect(page.locator(".ac-dir-title")).to_have_text("Planner")
        rows = page.locator(".ac-list [data-chat]")
        expect(rows).to_have_count(1)
        out["page_add"] = page.locator(".ac-dir-add").inner_text()
        out["page_search"] = search.get_attribute("placeholder")
        out["row"] = rows.first.locator(".ac-row-title").inner_text()
        out["row_dot"] = rows.first.locator(".as-dot").count()
        page.get_by_role("button", name="New conversation").click()
        dialog = page.get_by_role("dialog", name="New conversation")
        out["title_hint"] = dialog.get_by_label("Title").get_attribute("placeholder")
        out["remember"] = dialog.locator(".ac-pick").nth(1).inner_text()
        dialog.get_by_role("button", name="Start conversation").click()
        expect(rows).to_have_count(2)
        chat = page.locator(".ac-chat")
        # The new conversation opens beside its row, which is marked as the open one.
        # The dialog leaves with a short exit; until it has, the page behind it takes no typing.
        expect(dialog).to_be_hidden()
        expect(rows.filter(has_text="New conversation")).to_have_attribute("aria-current", "true")
        expect(chat.locator(".ac-head h2")).to_have_text("Planner")
        _say(chat, "Write the release notes")
        expect(chat.locator(".ac-agent")).to_have_count(1)
        expect(rows.filter(has_text="Write the release notes")).to_have_count(1)
        search.fill("release")
        results = page.get_by_role("navigation", name="Search results")
        expect(results.locator("[data-ac-hit]").first).to_be_visible()
        out["labels"] = results.locator(".ac-dir-label").all_inner_texts()
        out["hits"] = results.locator("[data-ac-hit] .ac-row-title").all_inner_texts()
        page.screenshot(path=str(live.root / "agents-search-wide.png"))
        return out

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["tabs"] == ["Agents 2", "Groups 1", "Runs"]
    assert out["open_line"] == 1
    assert (out["agents_add"], out["agents_search"]) == ("+ New agent", "Search agents")
    assert (out["groups_add"], out["groups_search"]) == ("+ New group", "Search groups")
    assert out["page_add"] == "+ New conversation"
    assert out["page_search"] == "Search Planner's conversations"
    assert (out["row"], out["row_dot"]) == ("First conversation", 0)
    assert out["title_hint"] == "Optional"
    assert "Remembering “First conversation”" in out["remember"]
    # The conversations whose names match come first, then the messages.
    assert out["labels"] == ["Conversations · 1", "Messages · 2"]
    assert set(out["hits"]) == {"Planner · Write the release notes"}


async def test_a_chat_change_rereads_only_the_lists_on_screen(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        expect(_card(page, "agent", "Planner")).to_be_visible()
        page.wait_for_load_state("networkidle")
        asked: list[str] = []
        reads = ("/api/ui/agent-chats/list", "/api/ui/agents/view", "/api/ui/agent-groups/view")
        page.on(
            "request",
            lambda r: asked.extend(p for p in reads if p in r.url),
        )
        event = {"type": "agent_chat", "chat": "direct:nobody", "change": "status"}
        live.call(live.svc.publish_event(event))
        page.wait_for_timeout(800)
        count = len(asked)
        # The Groups list was skipped while hidden: showing it reads it then.
        page.get_by_role("tab", name=re.compile("^Groups")).click()
        page.wait_for_timeout(500)
        return {"event": sorted(asked[:count]), "groups_tab": asked[count:]}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    # One chat list and the Agents list on screen; no Groups list, no full directory.
    assert out["event"] == ["/api/ui/agent-chats/list", "/api/ui/agents/view"], out
    assert "/api/ui/agent-groups/view" in out["groups_tab"], out


async def test_a_slow_page_never_replaces_the_one_picked_after_it(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        alpha = _agent(page, live, "Alpha")
        _agent(page, live, "Beta")
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-list [data-dir-agent]")).to_have_count(2)
        held: list[Any] = []
        page.route(f"**/api/ui/agents/{alpha['id']}/view", lambda route: held.append(route))
        _card(page, "agent", "Alpha").click()
        while not held:
            page.wait_for_timeout(50)
        _card(page, "agent", "Beta").click()
        heading = page.locator(".ac-list .ac-dir-title")
        expect(heading).to_have_text("Beta")
        held[0].continue_()
        page.wait_for_timeout(600)
        search = page.locator(".ac-list [data-ac-search]")
        return {"heading": heading.inner_text(), "search": search.get_attribute("placeholder")}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert (out["heading"], out["search"]) == ("Beta", "Search Beta's conversations")


async def test_an_agent_gone_before_its_page_loads_returns_to_the_list(live: Live) -> None:
    """A 404 sends the directory back to its list; the slow-page guard dropped that recovery,
    leaving the old rows dimmed (CodeRabbit on #247)."""

    def run(page: Any) -> dict[str, Any]:
        alpha = _agent(page, live, "Alpha")
        _agent(page, live, "Beta")
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-list [data-dir-agent]")).to_have_count(2)
        gone = '{"code": "not_found", "message": "agent not found", "details": {}}'
        page.route(
            f"**/api/ui/agents/{alpha['id']}/view",
            lambda route: route.fulfill(status=404, content_type="application/json", body=gone),
        )
        _card(page, "agent", "Alpha").click()
        page.wait_for_timeout(800)
        body = page.locator(".ac-list .ac-dir-body")
        return {
            "busy": body.get_attribute("aria-busy"),
            "on_page": page.locator(".ac-list .ac-dir-title").count(),
            "cards": page.locator(".ac-list [data-dir-agent]").count(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert (out["busy"], out["on_page"], out["cards"]) == (None, 0, 2)


async def test_new_conversation_waits_while_another_page_loads(live: Live) -> None:
    """Leaving a page cleared it at once but left its New conversation button, which then
    read the missing page and threw (CodeRabbit on #247)."""

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Alpha")
        beta = _agent(page, live, "Beta")
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-list [data-dir-agent]")).to_have_count(2)
        _card(page, "agent", "Alpha").click()
        expect(page.locator(".ac-list .ac-dir-title")).to_have_text("Alpha")
        held: list[Any] = []
        page.route(f"**/api/ui/agents/{beta['id']}/view", lambda route: held.append(route))
        # Straight from Alpha's page to Beta's, as its Open line or a link does.
        page.evaluate(
            """id => { const a = document.createElement("button");
                a.setAttribute("data-dir-agent", id);
                document.querySelector(".ac-list .ac-dir-body").appendChild(a); a.click(); }""",
            beta["id"],
        )
        while not held:
            page.wait_for_timeout(50)
        button = page.locator(".ac-list [data-dir-new]")
        clickable = button.count() > 0 and button.first.is_enabled()
        if button.count():
            button.first.click(force=True)
        held[0].continue_()
        expect(page.locator(".ac-list .ac-dir-title")).to_have_text("Beta")
        return {"clickable": clickable, "dialog": page.locator("[data-dir-form]").count()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["clickable"] is False and out["dialog"] == 0


async def test_a_chat_that_draws_late_leaves_the_cursor_in_the_search_box(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        held: list[Any] = []
        released: list[bool] = []
        page.route(
            "**/agent-chats/direct*/view*",
            lambda route: route.continue_() if released else held.append(route),
        )
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-list [data-dir-agent]")).to_have_count(1)
        search = page.locator(".ac-list [data-ac-search]")
        search.press_sequentially("Pl")
        released.append(True)
        for route in held:
            route.continue_()
        composer = page.locator(".ac-chat .ac-box")
        expect(composer).to_be_visible()
        page.keyboard.type("ann")
        return {"search": search.input_value(), "message": composer.input_value()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert (out["search"], out["message"]) == ("Plann", "")


async def test_a_search_is_run_again_after_a_refresh_that_failed(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-list [data-dir-agent]")).to_have_count(1)
        search = page.locator(".ac-list [data-ac-search]")
        search.fill("Plann")
        hit = page.locator(".ac-list nav[aria-label='Search results'] [data-dir-agent]")
        expect(hit).to_have_count(1)
        page.route(
            "**/api/ui/agent-chats/list",
            lambda r: r.fulfill(status=503, content_type="application/json", body="{}"),
        )
        _agent(page, live, "Builder")
        expect(page.locator(".ac-list")).to_contain_text("did not load")
        page.unroute("**/api/ui/agent-chats/list")
        _agent(page, live, "Writer")
        expect(hit).to_have_count(1)
        return {"search": search.input_value()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["search"] == "Plann"


async def test_an_agent_found_by_its_name_opens_its_page(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        _agent(page, live, "Builder")
        page.goto(f"{live.base_url}/agents")
        expect(page.locator(".ac-list [data-dir-agent]")).to_have_count(2)
        search = page.locator(".ac-list [data-ac-search]")
        search.fill("Plann")
        hit = page.locator(".ac-list nav[aria-label='Search results'] [data-dir-agent]")
        expect(hit).to_have_count(1)
        hit.click()
        expect(page.locator(".ac-list .ac-dir-title")).to_have_text("Planner")
        return {"search": search.input_value()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["search"] == ""
