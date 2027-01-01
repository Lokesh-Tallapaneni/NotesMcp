from veloce import TestClient

from notesmcp.core.wikilinks import extract_wikilink_titles, normalize_title
from notesmcp.services.markdown import render_markdown

HEADERS = {"X-Requested-With": "NotesMCP"}


def test_extract_titles_skips_code_internal_refs_and_duplicates() -> None:
    text = (
        "See [[Alpha]] and [[alpha ]] and [[Beta Note]].\n\n"
        "`[[InCode]]`\n\n```\n[[InFence]]\n```\n[[item:01ARZ3NDEKTSV4RRFFQ69G5FAV]]"
    )
    assert extract_wikilink_titles(text) == ["Alpha", "Beta Note"]


def test_render_resolved_ambiguous_and_unresolved() -> None:
    mapping = {
        normalize_title("One"): ["id1"],
        normalize_title("Many"): ["id2", "id3"],
        normalize_title("Ghost"): [],
    }
    html = render_markdown("[[One]] [[Many]] [[Ghost]]", mapping)
    assert '<a class="wikilink" href="/item/id1">One</a>' in html
    assert 'class="wikilink ambiguous"' in html and "2 items share this title" in html
    assert 'class="wikilink unresolved"' in html and 'data-create-title="Ghost"' in html


def test_render_leaves_wikilinks_alone_without_mapping_and_in_code() -> None:
    assert "wikilink" not in render_markdown("[[One]]")
    assert "wikilink" not in render_markdown("`[[One]]`", {normalize_title("One"): ["x"]})


def test_render_escapes_title_markup() -> None:
    html = render_markdown('[[<b>"x"</b>]]', {})
    assert "<b>" not in html


def _add(client: TestClient, title: str, body: str = "") -> str:
    r = client.post("/api/v1/items", json={"title": title, "body": body}, headers=HEADERS)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def test_item_page_links_wikilinks_and_records_backlinks(client: TestClient) -> None:
    target = _add(client, "Target Note")
    source = _add(client, "Source", "Refers to [[target note]] and [[Nope]].")
    html = client.get(f"/api/ui/items/{source}/view").json()["rendered_body"]
    assert f'href="/item/{target}">target note</a>' in html
    assert 'data-create-title="Nope"' in html
    incoming = client.get(f"/api/ui/items/{target}/view").json()["links"]["incoming"]
    assert [link["item_title"] for link in incoming] == ["Source"]


def test_editing_body_refreshes_backlinks(client: TestClient) -> None:
    target = _add(client, "Target Note")
    source = _add(client, "Source", "[[Target Note]]")
    client.patch(f"/api/v1/items/{source}", json={"body": "no links now"}, headers=HEADERS)
    assert client.get(f"/api/ui/items/{target}/view").json()["links"]["incoming"] == []
    client.patch(f"/api/v1/items/{source}", json={"body": "again [[Target Note]]"}, headers=HEADERS)
    assert len(client.get(f"/api/ui/items/{target}/view").json()["links"]["incoming"]) == 1


def test_a_link_written_as_the_title_reads_finds_a_title_with_markup(client: TestClient) -> None:
    # Pickers insert the title as it is shown ("Roadmap"), never its stored markup ("**Roadmap**").
    target = _add(client, "**Roadmap** for `v2`")
    _add(client, "Plain twin")
    source = _add(client, "Source", "See [[Roadmap for v2]] and [[plain twin]].")
    html = client.get(f"/api/ui/items/{source}/view").json()["rendered_body"]
    assert f'href="/item/{target}">Roadmap for v2</a>' in html
    incoming = client.get(f"/api/ui/items/{target}/view").json()["links"]["incoming"]
    assert [link["item_title"] for link in incoming] == ["Source"]


def test_a_stored_title_wins_over_a_title_that_only_reads_the_same(client: TestClient) -> None:
    exact = _add(client, "Roadmap")
    _add(client, "**Roadmap**")
    source = _add(client, "Source", "[[Roadmap]]")
    html = client.get(f"/api/ui/items/{source}/view").json()["rendered_body"]
    assert f'href="/item/{exact}">Roadmap</a>' in html


def test_ambiguous_title_is_not_recorded_as_backlink(client: TestClient) -> None:
    _add(client, "Twin")
    twin2 = _add(client, "Twin")
    _add(client, "Source", "[[Twin]]")
    assert client.get(f"/api/ui/items/{twin2}/view").json()["links"]["incoming"] == []


def test_a_heading_and_shown_text_are_read_apart_from_the_title() -> None:
    text = "[[Plan#Scope]] [[Plan|the plan]] [[C# notes]] [[Fix #12]] [[o/r#42 crash]] [[a#42]]"
    assert extract_wikilink_titles(text) == [
        "Plan", "C# notes", "Fix #12", "o/r#42 crash", "a#42",
    ]  # fmt: skip


def test_render_a_heading_link_and_shown_text() -> None:
    html = render_markdown("[[Plan#The Scope]] [[plan|<our> plan]]", {"plan": ["id1"]})
    assert '<a class="wikilink" href="/item/id1#h-the-scope">Plan \u203a The Scope</a>' in html
    assert '<a class="wikilink" href="/item/id1">&lt;our&gt; plan</a>' in html


def test_headings_get_ids_only_where_asked() -> None:
    body = "## The `Scope`\n\n## the scope\n"
    html = render_markdown(body, heading_ids=True)
    assert html.count("<h3 id=") == 1 and '<h3 id="h-the-scope">' in html
    assert "id=" not in render_markdown(body)


def test_a_renamed_note_still_opens_from_its_old_title(client: TestClient) -> None:
    target = _add(client, "First name")
    source = _add(client, "Source", "[[First name]] [[Nope]]")
    r = client.patch(f"/api/v1/items/{target}", json={"title": "Second name"}, headers=HEADERS)
    assert r.status_code == 200, r.text
    view = client.get(f"/api/ui/items/{source}/view").json()
    assert f'href="/item/{target}">First name</a>' in view["rendered_body"]
    assert view["wikilinks"] == {"first name": target}
