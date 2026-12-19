# ruff: noqa: F401, F811
"""Statuses, the queue and approvals on the Agents page, in a browser with fake runtimes."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from notesmcp.agent_sessions.runtime import TurnError
from notesmcp.agents import messaging
from tests.agent_sessions.fake_runtime import Script
from tests.e2e.test_agent_chats import (
    WIDE,
    H,
    Live,
    _agent,
    _browse,
    _conversations,
    _open_chat,
    _say,
    live,
)

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


def _held_agent(live: Live) -> Script:
    """Planner's first turn waits until the test lets it go; later turns answer at once."""
    gate = threading.Event()

    def behaviour(text: str, n: int) -> str:
        if n == 1:
            gate.wait(20)
        return f"re:{n}"

    script = Script(behaviour=behaviour)
    script.gate = gate  # type: ignore[attr-defined]
    live.scripts["planner"] = script
    return script


def _busy(page: Any, live: Live) -> Any:
    """Planner is answering "one"; the chat is open."""
    _agent(page, live, "Planner")
    page.goto(f"{live.base_url}/agents")
    chat = _open_chat(page, "Planner")
    _say(chat, "one")
    expect(chat.locator("[data-progress]")).to_be_visible()
    return chat


async def test_message_moves_from_queue_into_chat_when_picked_up(live: Live) -> None:
    script = _held_agent(live)

    def run(page: Any) -> dict[str, Any]:
        chat = _busy(page, live)
        # Each check waits for its state: the busy composer and the queue arrive by live events.
        expect(chat.get_by_role("textbox", name="Message")).to_have_attribute(
            "placeholder", "Enter queues it while Planner works"
        )
        _say(chat, "two")
        strip = chat.locator(".ac-queued")
        expect(strip).to_contain_text("two")
        expect(strip.locator(".meta").first).to_have_text(
            "Queued — Planner reads these after it finishes, together"
        )
        expect(chat.locator(".ac-log .ac-mine", has_text="two")).to_have_count(0)
        script.gate.set()  # type: ignore[attr-defined]
        # The first answer lands, then Planner takes "two" from the queue into the chat.
        expect(chat.locator(".ac-agent", has_text="re:1")).to_be_visible(timeout=15_000)
        expect(strip).to_be_hidden(timeout=15_000)
        expect(chat.locator(".ac-log .ac-mine", has_text="two")).to_be_visible()
        return {}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []


async def test_queued_messages_are_answered_together(live: Live) -> None:
    script = _held_agent(live)

    def run(page: Any) -> dict[str, Any]:
        chat = _busy(page, live)
        _say(chat, "two")
        _say(chat, "three")
        expect(chat.locator(".ac-queued-row")).to_have_count(2)
        script.gate.set()  # type: ignore[attr-defined]
        expect(chat.locator(".ac-agent", has_text="re:2")).to_be_visible()
        statuses = chat.locator(".ac-mine .ac-status").all_inner_texts()
        return {"statuses": statuses}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert script.turn == 2
    assert "two" in script.texts[1] and "three" in script.texts[1]
    assert [s.split(" ", 1)[1] for s in out["statuses"]] == ["Answered"] * 3


async def test_edit_queued_after_pickup_shows_it_moved(live: Live) -> None:
    script = _held_agent(live)

    def run(page: Any) -> dict[str, Any]:
        chat = _busy(page, live)
        _say(chat, "two")
        row = chat.locator(".ac-queued-row", has_text="two")
        row.get_by_role("button", name="Edit").click()
        area = chat.get_by_role("textbox", name="Queued message")
        area.fill("two, changed")
        script.gate.set()  # type: ignore[attr-defined]
        expect(chat.locator(".ac-agent", has_text="re:2")).to_be_visible()
        if area.is_visible():
            chat.get_by_role("button", name="Save").click()
        expect(chat.locator(".ac-queued")).to_be_hidden()
        return {
            "toasts": page.locator(".toast-stack").inner_text(),
            "in_log": chat.locator(".ac-log .ac-mine", has_text="two").all_inner_texts(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert len(out["in_log"]) == 1
    assert "two, changed" not in out["in_log"][0]
    assert "Changed:" not in out["toasts"]
    assert "Already started on: two" in out["toasts"]


def _hold(live: Live, body: str) -> None:
    sent = live.call(
        messaging.send_post(
            live.svc.cache, live.wake, from_prefix="amy", to_prefixes=["zed"], body=body
        )
    )
    assert sent.held == "approval"


def _pair(page: Any, live: Live, bodies: list[str]) -> Any:
    for prefix, name in (("amy", "Builder"), ("zed", "Reviewer")):
        live.call(messaging.register(live.svc.cache, prefix=prefix, display_name=name))
    for body in bodies:
        _hold(live, body)
    page.goto(f"{live.base_url}/agents")
    return _open_chat(page, "Builder and Reviewer")


async def test_approve_card_send_edit_and_dont_send(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        chat = _pair(page, live, ["please review", "check the tests", "delete the repo"])
        badge = page.locator(".ac-list .ac-badge").inner_text()
        cards = chat.locator(".ac-approve")
        expect(cards).to_have_count(3)
        first = chat.locator(".ac-post", has_text="please review")
        between = first.locator(".ac-meta b").inner_text()
        first.get_by_role("button", name="Send", exact=True).click()
        expect(cards).to_have_count(2)
        sent = page.locator(".toast-stack").inner_text()
        chat.locator(".ac-post", has_text="check the tests").get_by_role(
            "button", name="Edit"
        ).click()
        dialog = page.locator("#agent-chat-dialog")
        dialog.get_by_role("textbox", name="Message").fill("check the tests and docs")
        dialog.get_by_role("button", name="Send", exact=True).click()
        expect(cards).to_have_count(1)
        chat.locator(".ac-post", has_text="delete the repo").get_by_role(
            "button", name="Don't send"
        ).click()
        dialog.get_by_role("button", name="Don't send").click()
        expect(cards).to_have_count(0)
        expect(chat.locator(".ac-declined")).to_have_text("Not sent")
        expect(page.locator(".ac-list .ac-badge")).to_have_count(0)
        return {
            "badge": badge,
            "between": between,
            "sent": sent,
            "toasts": page.locator(".toast-stack").inner_text(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["badge"] == "3 to approve"
    assert out["between"] == "Builder → Reviewer"
    assert "Sent to Reviewer: please review" in out["sent"]
    assert "Sent to Reviewer: check the tests and docs" in out["toasts"]
    assert "Not sent: Builder's message to Reviewer" in out["toasts"]
    inbox = await messaging.recv(live.svc.cache, live.wake, recipient_prefix="zed")
    assert [m.body for m in inbox] == ["please review", "check the tests and docs"]


async def test_switch_to_auto_asks_about_waiting(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        chat = _pair(page, live, ["one", "two"])
        expect(chat.locator(".ac-approve")).to_have_count(2)
        mode = chat.locator("[data-ac-mode-menu]")
        mode.click()
        page.get_by_role("menuitemradio", name="Auto").click()
        dialog = page.locator("#agent-chat-dialog")
        question = dialog.locator("h2").inner_text()
        buttons = dialog.get_by_role("button").all_inner_texts()
        dialog.get_by_role("button", name="Send them").click()
        expect(chat.locator(".ac-approve")).to_have_count(0)
        expect(mode).to_contain_text("Auto")
        return {"question": question, "buttons": buttons}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["question"] == "Also send the 2 waiting messages?"
    assert out["buttons"] == ["Keep them waiting", "Send them"]
    inbox = await messaging.recv(live.svc.cache, live.wake, recipient_prefix="zed")
    assert sorted(m.body for m in inbox) == ["one", "two"]


async def test_failed_answer_offers_send_again(live: Live) -> None:
    def behaviour(text: str, n: int) -> str:
        if n == 1:
            raise TurnError("refused", "it refused the request")
        return f"re:{n}"

    live.scripts["planner"] = Script(behaviour=behaviour)

    def run(page: Any) -> dict[str, Any]:
        _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        chat_id = _conversations(page).first.get_attribute("data-chat")
        prefix = chat_id.split(":", 1)[1]
        # Sent with Planner picked from the @ menu, so a retry must still name Planner.
        page.evaluate(
            "([id, p]) => NM.server.agentChats.post(id, {body: 'do it', mentions: [p]})",
            [chat_id, prefix],
        )
        failed = chat.locator(".ac-mine.ac-failed", has_text="do it")
        expect(failed.locator(".ac-status")).to_contain_text("Failed: it refused the request")
        with page.expect_request(lambda r: r.method == "POST" and r.url.endswith("/posts")) as sent:
            failed.get_by_role("button", name="Send again").click()
        expect(chat.locator(".ac-agent", has_text="re:2")).to_be_visible()
        return {
            "mine": chat.locator(".ac-mine", has_text="do it").count(),
            "again": sent.value.post_data_json,
            "prefix": prefix,
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["mine"] == 2
    assert out["again"]["mentions"] == [out["prefix"]]


async def test_waiting_for_you_queue_sends_declines_with_a_reason_and_sends_all(
    live: Live,
) -> None:
    def run(page: Any) -> dict[str, Any]:
        _pair(page, live, ["please review", "delete the repo", "check the tests", "run the build"])
        queue = page.get_by_role("region", name="Waiting for you")
        heading = queue.locator("h3").inner_text()
        items = queue.locator(".ac-queue-item")
        expect(items).to_have_count(4)
        where = items.first.locator(".ac-queue-where").inner_text()
        items.first.get_by_role("button", name="Send", exact=True).click()
        expect(items).to_have_count(3)
        items.filter(has_text="delete the repo").get_by_role("button", name="Don't send").click()
        dialog = page.locator("#agent-chat-dialog")
        question = dialog.locator("h2").inner_text()
        dialog.get_by_role("textbox", name="Reason").fill("don't touch the repo")
        dialog.get_by_role("button", name="Don't send").click()
        expect(items).to_have_count(2)
        queue.get_by_role("button", name="Send all 2").click()
        expect(queue).to_have_count(0)
        return {
            "heading": heading,
            "where": where,
            "question": question,
            "toasts": page.locator(".toast-stack").inner_text(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["heading"] == "Waiting for you (4)"
    assert out["where"] == "Builder → Reviewer"
    assert out["question"] == "Don't send Builder's message to Reviewer?"
    assert "Sent to Reviewer: please review" in out["toasts"]
    assert "Not sent: Builder's message to Reviewer" in out["toasts"]
    assert "Sent 2 waiting messages" in out["toasts"]
    to_zed = await messaging.recv(live.svc.cache, live.wake, recipient_prefix="zed")
    assert [m.body for m in to_zed] == ["please review", "check the tests", "run the build"]
    [notice] = await messaging.recv(live.svc.cache, live.wake, recipient_prefix="amy")
    assert notice.body == "The person did not send your message to Reviewer: don't touch the repo"


async def test_a_message_nobody_takes_says_how_long_it_has_waited(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        page.clock.install()
        made = _agent(page, live, "Planner")
        # A stopped agent starts when a message reaches it; a chat you paused holds the message.
        group = page.request.post(
            f"{live.base_url}/api/v1/agent-groups",
            data={"name": "Launch", "members": [made["key_prefix"]]},
            headers=H,
        )
        assert group.status == 201, group.text()
        paused = page.request.patch(
            f"{live.base_url}/api/v1/agent-chats/{group.json()['chat']['id']}",
            data={"paused": True},
            headers=H,
        )
        assert paused.ok, paused.text()
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Launch")
        _say(chat, "are you there?")
        status = chat.locator(".ac-mine .ac-status")
        expect(status).to_contain_text("Waiting")
        before = status.inner_text()
        page.clock.fast_forward("06:00")
        expect(status).to_contain_text("no answer for 6 min")
        return {"before": before, "after": status.inner_text()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "no answer" not in out["before"]
    assert out["after"].endswith("· no answer for 6 min")


def _bounce_past_the_hop_limit(live: Live) -> None:
    """Builder and Reviewer answer each other in an Auto chat until one answer is held."""
    for prefix, name in (("amy", "Builder"), ("zed", "Reviewer")):
        live.call(messaging.register(live.svc.cache, prefix=prefix, display_name=name))
    live.call(
        live.svc.cache.agents.ensure_pair_chat("amy", "zed", mode="auto", now="2026-12-15T10:00Z")
    )
    last = None
    for i in range(messaging.MAX_HOPS + 2):
        sender, to = ("amy", "zed") if i % 2 == 0 else ("zed", "amy")
        send = messaging.send_post(
            live.svc.cache, live.wake, from_prefix=sender, to_prefixes=[to],
            body=f"round {i}", reply_to=last,
        )  # fmt: skip
        last = live.call(send).post_id


async def test_a_message_held_at_the_hop_limit_says_why(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _bounce_past_the_hop_limit(live)
        page.goto(f"{live.base_url}/agents")
        queue = page.get_by_role("region", name="Waiting for you")
        expect(queue.locator(".ac-queue-item")).to_have_count(1)
        chat = _open_chat(page, "Builder and Reviewer")
        card = chat.locator(".ac-approve")
        expect(card).to_have_count(1)
        return {
            "queue": queue.locator(".ac-queue-item .meta").last.inner_text(),
            "card": card.locator(".meta").inner_text(),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["queue"] == "These agents keep answering each other"
    assert out["card"] == "Waiting for your approval: these agents keep answering each other"
