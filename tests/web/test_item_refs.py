"""Items carry a short id people quote (#123, repo#42, AB#1234), and search finds an item by it."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.registry import lookup


def _find(client: TestClient, q: str) -> list[str]:
    body = client.get("/api/v1/queries/search", params={"q": q}).json()
    return [str(i["id"]) for i in body["items"]]


def _synced(client: TestClient, source: str, external_id: str, title: str) -> str:
    cache = client.app.state.service.cache
    item_id = f"{source}-{external_id}"
    asyncio.run(
        cache.upsert_item(
            id=item_id, source=source, external_id=external_id, title=title, is_task=True
        )
    )
    return item_id


def test_a_new_item_has_a_number_and_reads_as_hash_number(client: TestClient) -> None:
    first = client.post("/api/v1/items", json={"title": "Buy milk"}).json()
    second = client.post("/api/v1/items", json={"title": "Pay rent"}).json()
    assert second["number"] == first["number"] + 1
    assert second["ref"] == f"#{second['number']}"
    fetched = client.get(f"/api/v1/items/{second['id']}").json()["item"]
    assert (fetched["number"], fetched["ref"]) == (second["number"], second["ref"])


@pytest.mark.parametrize(
    ("source", "external_id", "ref"),
    [("github", "acme/web#42", "web#42"), ("azure", "1234", "AB#1234")],
)
def test_a_synced_item_reads_as_its_source_numbers_it(
    source: str, external_id: str, ref: str
) -> None:
    own = lookup.get(source).item_ref
    assert own is not None and own(external_id) == ref


def test_providers_without_a_number_of_their_own_fall_back_to_hash_number() -> None:
    for source in ("local", "todoist", "notion"):
        assert lookup.get(source).item_ref is None


def test_searching_hash_number_finds_exactly_that_item(client: TestClient) -> None:
    made = client.post("/api/v1/items", json={"title": "Write report"}).json()
    client.post("/api/v1/items", json={"title": f"Mentions {made['number']} in its title"})
    assert _find(client, made["ref"]) == [made["id"]]
    assert _find(client, "#99999") == []


def test_searching_a_sources_own_number_finds_the_synced_item(client: TestClient) -> None:
    issue = _synced(client, "github", "acme/web#42", "Login fails")
    other = _synced(client, "github", "acme/api#42", "Other repo")
    work = _synced(client, "azure", "1234", "Board item")
    assert _find(client, "web#42") == [issue]
    assert _find(client, "api#42") == [other]
    assert _find(client, "ab#1234") == [work]
    assert _find(client, "nowhere#7") == []


def test_a_hash_word_is_still_a_tag(client: TestClient) -> None:
    made = client.post("/api/v1/items", json={"title": "Tagged", "tags": ["urgent"]}).json()
    assert _find(client, "#urgent") == [made["id"]]


def test_a_note_links_the_item_it_quotes_by_number(client: TestClient) -> None:
    target = client.post("/api/v1/items", json={"title": "Fix login"}).json()
    note = client.post(
        "/api/v1/items", json={"title": "Plan", "body": f"Waiting on {target['ref']}."}
    ).json()
    html = client.get(f"/api/ui/items/{note['id']}/view").json()["rendered_body"]
    assert f'href="/item/{target["id"]}">{target["ref"]}</a>' in html


def test_the_item_view_maps_only_quoted_numbers_that_are_items(client: TestClient) -> None:
    """The phone renders bodies itself: it links a #123 only when the server named its item."""
    target = client.post("/api/v1/items", json={"title": "Fix login"}).json()
    body = f"Waiting on {target['ref']}; colour #999999 is no item."
    note = client.post("/api/v1/items", json={"title": "Plan", "body": body}).json()
    view = client.get(f"/api/ui/items/{note['id']}/view").json()
    assert view["item_refs"] == {target["ref"]: target["id"]}


@pytest.mark.parametrize("digits", ["9223372036854775808", "9" * 5000])
def test_a_number_too_long_for_an_item_is_refused_not_a_server_error(
    client: TestClient, digits: str
) -> None:
    r = client.get("/api/v1/queries/search", params={"q": f"#{digits}"})
    assert (r.status_code, r.json()["details"]["field"]) == (422, "query")


def test_a_zero_padded_number_is_still_that_item() -> None:
    """The size guard counted leading zeros, so #0…01 (item 1) was refused (CodeRabbit on #247)."""
    from notesmcp.core.search_query import parse_search_query

    assert parse_search_query("#" + "0" * 30 + "1").number == 1


def test_many_leading_zeros_or_another_scripts_digits_still_name_the_item() -> None:
    """Past 4,300 digits int() raised (a 500), and Arabic-Indic zeros were counted as digits."""
    from notesmcp.core.search_query import parse_search_query

    assert parse_search_query("#" + "0" * 5000 + "1").number == 1
    assert parse_search_query("#" + "\u0660" * 19 + "\u0661").number == 1
