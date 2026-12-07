"""C5 (design C05): the packaged "what changed" note and the endpoint behind the Updated notice."""

from __future__ import annotations

from veloce import TestClient

from notesmcp import whats_new


def test_the_newest_release_and_its_bullets_are_read_from_the_packaged_file() -> None:
    release, notes = whats_new.latest()
    assert release and len(notes) >= 3
    assert all(not n.startswith("-") and n for n in notes)


def test_only_the_newest_section_is_returned(monkeypatch) -> None:
    monkeypatch.setattr(whats_new, "_text", lambda: "## new\n- one\n- two\n\n## old\n- ancient\n")
    assert whats_new.latest() == ("new", ["one", "two"])


def test_no_file_means_no_note(monkeypatch) -> None:
    monkeypatch.setattr(whats_new, "_text", lambda: "")
    assert whats_new.latest() == ("", [])


def test_the_endpoint_returns_release_and_notes(authed_client: TestClient) -> None:
    body = authed_client.get("/api/ui/nav/about").json()
    assert body["release"] and isinstance(body["notes"], list) and body["notes"]


def test_the_shell_tells_the_page_which_release_this_is(authed_client: TestClient) -> None:
    html = authed_client.get("/tasks").text
    assert f'<meta name="release" content="{whats_new.latest()[0]}">' in html
