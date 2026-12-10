"""Task statuses for icon rows, and search snippets that are plain text."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from notesmcp.cache._search import tidy_snippet
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _make(client: TestClient, title: str, *, is_task: bool = True, **extra: object) -> str:  # noqa: F811
    body = {"title": title, "is_task": is_task, **extra}
    return str(client.post("/api/v1/items", json=body, headers=H).json()["id"])


def _due(client: TestClient, item: str, delta: timedelta) -> None:  # noqa: F811
    due = (datetime.now(UTC) + delta).isoformat()
    client.patch(f"/api/v1/items/{item}", json={"due": due}, headers=H)


def _statuses(client: TestClient, *ids: str) -> dict[str, dict[str, object]]:  # noqa: F811
    r = client.get("/api/v1/tasks/statuses", params={"ids": ",".join(ids)}, headers=H)
    assert r.status_code == 200
    return r.json()


def test_each_task_reports_overdue_waiting_open_or_done(client: TestClient) -> None:  # noqa: F811
    late, blocker, blocked, plain, finished = (
        _make(client, "late"),
        _make(client, "blocker"),
        _make(client, "blocked"),
        _make(client, "plain"),
        _make(client, "finished"),
    )
    _due(client, late, timedelta(days=-4))
    client.post(
        "/api/v1/dependencies",
        json={"blocker_id": blocker, "blocked_id": blocked},
        headers=H,
    )
    client.patch(f"/api/v1/items/{finished}", json={"done": True}, headers=H)
    got = _statuses(client, late, blocker, blocked, plain, finished)
    assert got[late]["status"] == "overdue" and got[late]["days_overdue"] >= 3
    assert got[blocked]["status"] == "waiting" and got[blocked]["waiting_on"] == 1
    assert got[blocker]["status"] == "open" and got[plain]["status"] == "open"
    assert got[finished]["status"] == "done"


def test_notes_and_unknown_ids_are_left_out(client: TestClient) -> None:  # noqa: F811
    note = _make(client, "a note", is_task=False)
    task = _make(client, "a task")
    got = _statuses(client, note, task, "01JZZZZZZZZZZZZZZZZZZZZZZZ")
    assert list(got) == [task]


def test_no_ids_means_an_empty_answer(client: TestClient) -> None:  # noqa: F811
    assert _statuses(client) == {}


def test_more_than_a_hundred_ids_are_refused(client: TestClient) -> None:  # noqa: F811
    ids = [f"id{n}" for n in range(101)]
    r = client.get("/api/v1/tasks/statuses", params={"ids": ",".join(ids)}, headers=H)
    assert r.status_code == 422 and "100" in r.text


def test_exactly_a_hundred_ids_are_accepted(client: TestClient) -> None:  # noqa: F811
    ids = [f"id{n}" for n in range(100)]
    assert (
        client.get("/api/v1/tasks/statuses", params={"ids": ",".join(ids)}, headers=H).status_code
        == 200
    )


# ---------------------------------------------------------------- snippets


@pytest.mark.parametrize(
    ("raw", "plain"),
    [
        ("\x02Button\x03 appears", "[Button] appears"),
        ("## Acceptance\n- [x] \x02Button\x03 appears", "Acceptance [Button] appears"),
        ("- [ ] Merchant \x02validation\x03", "Merchant [validation]"),
        (
            "see [the docs](https://example.test/a) for \x02wallets\x03",
            "see the docs for [wallets]",
        ),
        ("**bold** and `code` and ~~gone~~", "bold and code and gone"),
        ("> quoted \x02line\x03\n1. first", "quoted [line] first"),
        ("stray ] and [ brackets", "stray and brackets"),
        ("", ""),
        # A match in a link's label keeps the label and drops the target.
        ("[\x02PLA-1\x03](https://tracker.example.com/PLA-1) fix", "[PLA-1] fix"),
        # Cut in the middle of a link: the cut keeps its mark, the link syntax goes.
        (
            "…runbooks/\x02platform\x03), [dashboard](https://grafana.example.com/d/\x02platform\x03…",
            "…dashboard…",
        ),
        ("…book](https://example.com/b) and \x02more\x03…", "…book and [more]…"),
        ("…escalate after 15 minutes without", "…escalate after 15 minutes without"),
        ("| Step | Cmd |\n|---|---|\n| 1 | `\x02kubectl\x03` get", "Step Cmd 1 [kubectl] get"),
    ],
)
def test_snippets_are_plain_text_with_only_real_matches_marked(raw: str, plain: str) -> None:
    assert tidy_snippet(raw) == plain


def test_a_task_box_is_never_read_as_a_highlight() -> None:
    assert "[x]" not in tidy_snippet("- [x] done \x02thing\x03") and "[x" not in tidy_snippet("[x]")


def test_search_returns_a_plain_snippet_with_the_match_marked(client: TestClient) -> None:  # noqa: F811
    _make(
        client,
        "Wallets item",
        body="Apple Pay.\n\n## Acceptance\n- [x] Button appears\n- [ ] Merchant validation",
    )
    r = client.get("/api/v1/queries/find-items?q=button&limit=5", headers=H).json()
    snippet = r["items"][0]["snippet"]
    assert "[Button]" in snippet
    assert "##" not in snippet and "[x]" not in snippet and "- " not in snippet
