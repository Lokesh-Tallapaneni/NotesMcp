"""Search explains itself: a closer spelling when nothing matches, a hint on a bad query."""

from __future__ import annotations

import pytest
from veloce import TestClient

from notesmcp.core.errors import ValidationError
from notesmcp.core.search_query import parse_search_query
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _seed(client: TestClient) -> None:  # noqa: F811
    for title in ("Wallets", "Wallets spec", "Payments API contract"):
        client.post("/api/v1/items", json={"title": title}, headers=H)


def _search(client: TestClient, text: str) -> dict:  # noqa: F811
    return client.get(f"/api/v1/queries/find-items?q={text}&limit=20&remote=off", headers=H).json()


def test_a_misspelled_word_suggests_the_spelling_that_has_results(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    data = _search(client, "walets")
    assert data["items"] == []
    assert data["did_you_mean"] == "wallets" and data["did_you_mean_count"] == 2


def test_a_search_with_results_makes_no_suggestion(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    data = _search(client, "wallets")
    assert data["items"] and data.get("did_you_mean") is None


def test_gibberish_has_no_close_match(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    data = _search(client, "qqqzzzxx")
    assert data["items"] == [] and data.get("did_you_mean") is None


@pytest.mark.parametrize("text", ["#walets", "tag:walets", "two words"])
def test_only_a_single_plain_word_is_corrected(client: TestClient, text: str) -> None:  # noqa: F811
    _seed(client)
    assert _search(client, text.replace(" ", "%20").replace("#", "%23")).get("did_you_mean") is None


def test_a_later_page_does_not_suggest(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    r = client.get(
        "/api/v1/queries/find-items?q=walets&limit=5&offset=5&remote=off", headers=H
    ).json()
    assert r.get("did_you_mean") is None


@pytest.mark.parametrize(
    ("query", "hint"),
    [("is:opn", "open"), ("is:overdu", "overdue"), ("due:tody", "today")],
)
def test_a_mistyped_value_names_the_closest_valid_one(query: str, hint: str) -> None:
    with pytest.raises(ValidationError, match=f"did you mean '{hint}'"):
        parse_search_query(query)


def test_a_value_with_no_close_match_gets_no_hint() -> None:
    with pytest.raises(ValidationError) as err:
        parse_search_query("is:zzzzzzzz")
    assert "did you mean" not in str(err.value)


def test_the_api_reports_the_bad_query_as_a_validation_error(client: TestClient) -> None:  # noqa: F811
    r = client.get("/api/v1/queries/find-items?q=is:overdu&remote=off", headers=H)
    assert r.status_code == 422 and "did you mean 'overdue'" in r.json()["message"]


def test_an_empty_search_counts_the_matches_the_lists_hide(client: TestClient) -> None:  # noqa: F811
    # Hidden items stay out of the results (B-B1); an empty answer says they exist.
    made = [
        client.post("/api/v1/items", json={"title": f"Kestrel {n}"}, headers=H).json()["id"]
        for n in range(3)
    ]
    for action, ids in (("snooze", made[:1]), ("archive", made[1:2])):
        body = {
            "action": action,
            "ids": ids,
            **({"until": "tomorrow 9am"} if action == "snooze" else {}),
        }
        assert client.post("/api/v1/bulk/apply", json=body, headers=H).status_code == 200
    assert _search(client, "kestrel")["items"] and "hidden_matches" not in _search(
        client, "kestrel"
    )
    client.post("/api/v1/bulk/apply", json={"action": "archive", "ids": made[2:]}, headers=H)
    data = _search(client, "kestrel")
    assert data["items"] == []
    assert data["hidden_matches"] == 3


def test_an_empty_search_with_nothing_hidden_says_nothing_more(client: TestClient) -> None:  # noqa: F811
    _seed(client)
    assert "hidden_matches" not in _search(client, "qqqzzzxx")
