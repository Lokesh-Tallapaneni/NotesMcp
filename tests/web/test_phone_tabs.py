"""The phone bar's tabs are chosen once on the server, for the web phone bar and Android."""

from __future__ import annotations

import asyncio
import re

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app, restore_phone_tabs
from tests.web.conftest import _build_aggregator, client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}
URL = "/api/v1/settings/phone-tabs"
DEFAULT = ["today", "inbox", "tasks", "notes"]


def _bar(page: str) -> list[str]:
    nav = page.split('<nav class="tabbar"', 1)[1].split("</nav>", 1)[0]
    return re.findall(r'<a href="/([a-z]+)"(?![^>]*\bhidden\b)', nav)


def test_the_bar_is_today_inbox_tasks_notes_until_chosen(client: TestClient) -> None:  # noqa: F811
    assert client.get(URL).json() == {"tabs": DEFAULT}
    assert _bar(client.get("/today").text) == DEFAULT


def test_chosen_tabs_are_saved_in_menu_order_and_drawn(client: TestClient) -> None:  # noqa: F811
    r = client.put(URL, json={"tabs": ["upcoming", "review", "today"]}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json() == {"tabs": ["today", "review", "upcoming"]}
    assert client.get(URL).json() == {"tabs": ["today", "review", "upcoming"]}
    assert _bar(client.get("/today").text) == ["today", "review", "upcoming"]


def test_menu_is_current_on_a_page_that_left_the_bar(client: TestClient) -> None:  # noqa: F811
    client.put(URL, json={"tabs": ["today", "upcoming"]}, headers=H)
    menu = client.get("/tasks").text.split('id="tab-menu"', 1)[1].split(">", 1)[0]
    assert 'aria-current="true"' in menu
    menu = client.get("/upcoming").text.split('id="tab-menu"', 1)[1].split(">", 1)[0]
    assert "aria-current" not in menu


@pytest.mark.parametrize(
    "bad",
    [[], ["today", "inbox", "tasks", "notes", "review"], ["today", "today"], ["settings"], ["x"]],
)
def test_a_bad_choice_is_refused_and_nothing_changes(
    client: TestClient,  # noqa: F811
    bad: list[str],
) -> None:
    client.put(URL, json={"tabs": ["today", "review"]}, headers=H)
    r = client.put(URL, json={"tabs": bad}, headers=H)
    assert r.status_code == 422
    assert r.json()["details"]["field"] == "tabs"
    assert client.get(URL).json() == {"tabs": ["today", "review"]}


def test_a_restart_draws_the_saved_bar() -> None:
    svc = asyncio.run(_build_aggregator())
    try:
        first = TestClient(create_app(service=svc))
        assert first.put(URL, json={"tabs": ["inbox", "notes"]}, headers=H).status_code == 200
        restarted = create_app(service=svc)
        asyncio.run(restore_phone_tabs(restarted))
        assert _bar(TestClient(restarted).get("/today").text) == ["inbox", "notes"]
    finally:
        asyncio.run(svc.cache.close())
