"""Ten questions people ask of their notes, and the note that must come back for each."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services.gather import gather_context
from tests.mcp_server._helpers import make_server, make_service, mcp_call, mcp_raw

FILLER = "\n\n".join(f"Paragraph {n} on nothing in particular." for n in range(200))
NOTES = {
    "Pricing decision": "We chose per-seat pricing because usage was hard to predict.\n\n[[Plans]]",
    "Plans": "Free, Team and Business. Team costs 9 a month.",
    "Kitchen renovation": f"# Ideas\n\n{FILLER}\n\n# Budget\n\nThe plumber quoted 4200.\n",
    "Call with the dentist": "Root canal booked, bring the insurance card.",
    "Login outage": "Cause: the session cache ran out of memory. Fix: raised the limit.",
    "Retro March": "Deploys were slow. Action: cache the build layers.",
    "Trip to Lisbon": "Hotel near Alfama, flight TP1234 at 07:40.",
    "Interview notes": "Strong on databases, weaker on testing. Lean yes.",
    "Backup policy": "Nightly dump, kept 30 days, restore tested each quarter.",
    "Router setup": "Guest network is separate. Admin page on port 8443.",
}
QUESTIONS = [
    ("why did we choose per-seat pricing?", "Pricing decision", "hard to predict"),
    ("what does the Team plan cost?", "Plans", "9 a month"),
    ("how much did the plumber quote for the kitchen?", "Kitchen renovation", "4200"),
    ("what should I bring to the dentist?", "Call with the dentist", "insurance card"),
    ("what caused the login outage", "Login outage", "out of memory"),
    ("what did we say about slow deploys in the retro?", "Retro March", "build layers"),
    ("when is my flight to Lisbon", "Trip to Lisbon", "07:40"),
    ("what did we think of the interview candidate's testing?", "Interview notes", "Lean yes"),
    ("how long are backups kept?", "Backup policy", "30 days"),
    ("which port is the router admin page on?", "Router setup", "8443"),
]


# What a note holds around its answer: about 1,800 characters that answer nothing.
AROUND = "\n\n".join(f"Paragraph {n} is about something else entirely." for n in range(40))


async def _world(*, long: bool = False) -> Any:
    svc = await make_service()
    server = await make_server(svc)
    for title, text in reversed(NOTES.items()):
        body = f"{AROUND}\n\n{text}\n\n{AROUND}" if long else text
        await mcp_call(server, "create_item", title=title, body=body)
    return svc, server


@pytest.mark.parametrize(("question", "title", "answer"), QUESTIONS)
async def test_the_note_with_the_answer_is_among_the_first(
    question: str, title: str, answer: str
) -> None:
    _, server = await _world()
    pack = await mcp_call(server, "gather_context", question=question, max_chars=4000)
    first = {p["title"]: p["text"] for p in pack["passages"][:3]}
    assert answer in first.get(title, ""), [p["title"] for p in pack["passages"]]
    assert pack["chars"] == sum(len(p["text"]) for p in pack["passages"]) <= 4000


async def test_linked_notes_follow_the_matches_and_say_why() -> None:
    _, server = await _world()
    pack = await mcp_call(server, "gather_context", question="per-seat usage predict")
    assert [(p["title"], p["why"]) for p in pack["passages"][:2]] == [
        ("Pricing decision", "matches the question"),
        ("Plans", "linked from 'Pricing decision'"),
    ]


async def test_an_item_alone_brings_itself_and_what_links_to_it() -> None:
    svc, server = await _world()
    [plans] = [r for r in await svc.cache.find_item_rows() if r["title"] == "Plans"]
    pack = await mcp_call(server, "gather_context", item_id=plans["id"])
    assert [p["title"] for p in pack["passages"]] == ["Plans", "Pricing decision"]


async def _search_and_read(server: Any, question: str, answer: str) -> tuple[int, int, bool]:
    """Calls and characters to reach ``answer`` with search_items, then get_item hit by hit."""
    words = [w for w in re.findall(r"[a-z0-9]+", question.lower()) if len(w) > 3]
    sent = [("search_items", {"q": " OR ".join(words), "limit": 5})]
    calls = chars = 0
    while sent:
        tool, arguments = sent.pop(0)
        raw = (await mcp_raw(server, tool, **arguments))["content"][0]["text"]
        calls, chars = calls + 1, chars + len(raw)
        if answer in raw:
            return calls, chars, True
        if tool == "search_items":
            sent = [("get_item", {"item_id": i["id"]}) for i in json.loads(raw)["items"]]
    return calls, chars, False


@pytest.mark.parametrize("long", [False, True], ids=["short notes", "long notes"])
async def test_the_ten_questions_cost_less_than_searching(long: bool) -> None:
    _, server = await _world(long=long)
    gathered, searched, answered = [0, 0], [0, 0], 0
    for question, title, answer in QUESTIONS:
        raw = await mcp_raw(server, "gather_context", question=question, max_chars=2000)
        text = raw["content"][0]["text"]
        passages = json.loads(text)["passages"]
        answered += any(p["title"] == title and answer in p["text"] for p in passages)
        gathered = [gathered[0] + 1, gathered[1] + len(text)]
        calls, chars, _ = await _search_and_read(server, question, answer)
        searched = [searched[0] + calls, searched[1] + chars]
    cost = f"{answered} answered, gathered {gathered}, searched {searched}"
    print("COST", cost)
    assert answered >= 8 and gathered[1] < searched[1], cost
    # A short note's answer already shows in the search hit, so only the characters differ there.
    assert gathered[0] <= searched[0], cost


async def test_blockers_the_parent_and_records_come_along_and_steps_goes_further() -> None:
    svc = await make_service()
    server = await make_server(svc)
    made = {
        title: (await mcp_call(server, "create_item", title=title, body=body, is_task=True))["id"]
        for title, body in (
            ("Ship zebra", "the release"),
            ("Get approval", "ask legal"),
            ("Launch", "the whole project"),
            ("Draft terms", "first version"),
        )
    }
    await mcp_call(
        server, "create_link", from_item_id=made["Get approval"], to_item_id=made["Ship zebra"],
        link_type="blocks",
    )  # fmt: skip
    await mcp_call(
        server, "create_link", from_item_id=made["Draft terms"], to_item_id=made["Get approval"],
        link_type="blocks",
    )  # fmt: skip
    await mcp_call(server, "update_item", item_id=made["Ship zebra"], parent_id=made["Launch"])
    project = await svc.create_project("P")
    fields = [{"name": "name", "kind": "text"}, {"name": "city", "kind": "text"}]
    definition = {"name": "Company", "fields": fields}
    await mcp_call(
        server, "create_record_type", project_id=project.id, definition=definition
    )  # fmt: skip
    record = await mcp_call(
        server, "write_record", project_id=project.id, type_name="Company",
        values={"name": "Acme", "city": "Lisbon"},
    )  # fmt: skip
    await mcp_call(
        server, "create_link", from_record_id=record["record"]["id"], to_item_id=made["Ship zebra"]
    )
    near = await mcp_call(server, "gather_context", question="zebra")
    why = {p["title"]: p["why"] for p in near["passages"]}
    assert why == {
        "Ship zebra": "matches the question",
        "Get approval": "blocks 'Ship zebra'",
        "Launch": "parent of 'Ship zebra'",
        "Acme": "record linked to 'Ship zebra'",
    }
    company = near["passages"][-1]
    assert company["record_type"] == "Company" and company["text"] == "name: Acme\ncity: Lisbon"
    far = await mcp_call(server, "gather_context", question="zebra", steps=2)
    assert {p["title"]: p["why"] for p in far["passages"]} == {
        **why,
        "Draft terms": "blocks 'Get approval'",
    }


async def test_a_limited_key_is_shown_no_hidden_neighbour() -> None:
    svc = await make_service()
    ours, theirs = await svc.create_project("Ours"), await svc.create_project("Theirs")
    hidden = await svc.add_item(title="Hidden", project_id=theirs.id, is_task=True)
    seen = await svc.add_item(title="Zebra", project_id=ours.id, is_task=True)
    await svc.add_dependency(hidden.id, seen.id)
    await svc.cache.set_item_parent(item_id=str(seen.id), parent_id=str(hidden.id))
    fence = await ak.expand_fence(svc.cache, [(ours.id, "read")])
    with acting_as(Actor(prefix="k", label="bot", scope="read", fence=fence)):
        pack = await gather_context(svc, question="zebra", item_id=None, max_chars=4000, steps=2)
    assert [p["title"] for p in pack["passages"]] == ["Zebra"] and pack["left_out"] == []


async def test_a_cut_passage_names_its_headings_and_a_synced_item_when_it_was_read() -> None:
    svc, _ = await _world()
    at = datetime(2026, 5, 1, tzinfo=UTC)
    await svc.cache.upsert_item(
        id="G", source="github", external_id="r#1", title="Quokka", body="quokka bug"
    )
    await svc.cache.set_source_sync_state("github", last_sync_at=at, last_error=None)
    pack = await gather_context(svc, question="plumber budget", item_id=None, max_chars=4000)
    [kitchen] = [p for p in pack["passages"] if p["title"] == "Kitchen renovation"]
    assert kitchen["truncated"] and kitchen["headings"] == ["Budget"]
    assert "synced_at" not in kitchen
    pack = await gather_context(svc, question="quokka", item_id=None, max_chars=4000)
    assert pack["passages"][0]["synced_at"] == at.isoformat()
    with pytest.raises(ValidationError, match="steps"):
        await gather_context(svc, question="x", item_id=None, max_chars=4000, steps=3)


async def test_what_has_no_room_is_named() -> None:
    svc = await make_service()
    now = datetime(2026, 1, 1, tzinfo=UTC)
    for n in range(6):
        await svc.cache.upsert_item(
            id=f"I{n}", source="local", external_id=f"I{n}", title=f"Report {n}",
            body="report " * 400, updated_at=now,
        )  # fmt: skip
    pack = await gather_context(svc, question="report", item_id=None, max_chars=1000)
    assert pack["left_out"] and pack["chars"] <= 1000
    assert len(pack["passages"]) + len(pack["left_out"]) == 6


async def test_an_empty_question_and_a_bad_size_are_refused() -> None:
    svc = await make_service()
    with pytest.raises(ValidationError, match="question"):
        await gather_context(svc, question="what is it?", item_id=None, max_chars=4000)
    with pytest.raises(ValidationError, match="max_chars"):
        await gather_context(svc, question="x", item_id=None, max_chars=10)
    with pytest.raises(NotFoundError):
        await gather_context(svc, question="", item_id="nope", max_chars=4000)
