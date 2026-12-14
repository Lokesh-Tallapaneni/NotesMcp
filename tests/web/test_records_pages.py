"""The record pages are shells: the right template, the right data hooks, the right nav entry."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


def _root(html: str) -> dict[str, str]:
    tag = re.search(r'<div[^>]*id="records-root"[^>]*>', html)
    assert tag, "the page has no records-root"
    return dict(re.findall(r'data-([a-z-]+)="([^"]*)"', tag.group(0)))


def test_the_types_page_is_a_shell_for_the_overview(client: TestClient) -> None:  # noqa: F811
    response = client.get("/records", headers=H)
    assert response.status_code == 200
    html = response.text
    assert _root(html)["view"] == "types"
    assert "/static/records.js?v=" in html
    assert re.search(r'<a class="nav-link" href="/records" aria-current="page"[^>]*>', html)


def test_the_table_page_names_its_project_and_type(client: TestClient) -> None:  # noqa: F811
    html = client.get("/records/PROJ1/Job%20offers", headers=H).text
    data = _root(html)
    assert (data["view"], data["project"], data["type"]) == ("table", "PROJ1", "Job offers")


def test_the_schema_page_names_its_project_and_type(client: TestClient) -> None:  # noqa: F811
    data = _root(client.get("/records/PROJ1/Job/schema", headers=H).text)
    assert (data["view"], data["project"], data["type"]) == ("schema", "PROJ1", "Job")
    new = _root(client.get("/records/PROJ1/_new/schema", headers=H).text)
    assert (new["view"], new["project"], new["type"]) == ("schema", "PROJ1", "")


def test_the_record_page_names_its_record(client: TestClient) -> None:  # noqa: F811
    data = _root(client.get("/record/REC1", headers=H).text)
    assert (data["view"], data["record"]) == ("record", "REC1")


@pytest.mark.parametrize("path", ["/today", "/notes", "/projects"])
def test_other_pages_link_to_records_without_marking_it_current(
    client: TestClient,  # noqa: F811
    path: str,
) -> None:
    html = client.get(path, headers=H).text
    assert re.search(r'<a class="nav-link" href="/records"[ >]', html)
    assert 'href="/records" aria-current' not in html


def test_the_records_script_is_only_loaded_by_the_record_pages(client: TestClient) -> None:  # noqa: F811
    assert "/static/records.js" not in client.get("/today", headers=H).text
    assert "/static/records.js" in client.get("/record/REC1", headers=H).text


def test_every_record_list_the_pages_read_asks_for_a_page_that_fits() -> None:
    # Long summary fields would otherwise leave the table empty with "the page would be over ...".
    script = (Path(__file__).resolve().parents[2] / "src/notesmcp/web/static/records.js").read_text(
        encoding="utf-8"
    )
    calls = script.split("NM.server.records.find(")[1:]
    assert calls and all("fit: true" in call.split(".then(")[0] for call in calls)
