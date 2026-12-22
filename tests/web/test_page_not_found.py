"""A mistyped page address answers a page in the app shell; programs keep the JSON error shape.

Before: a browser opening /item/ or /no-such-page saw raw JSON ({"code": "route_not_found", ...}).
"""

from __future__ import annotations

import pytest
from veloce import TestClient

BROWSER = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


@pytest.mark.parametrize("path", ["/no-such-page", "/item/"])
def test_a_browser_gets_a_not_found_page_in_the_shell(client: TestClient, path: str) -> None:
    response = client.get(path, headers=BROWSER)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Page not found" in response.text
    assert f"Nothing lives at {path}" in response.text
    assert 'href="/today"' in response.text and "Go to Today" in response.text
    assert 'class="side"' in response.text  # the app shell, with its sidebar


@pytest.mark.parametrize("path", ["/api/v1/no-such-route", "/api/ui/no-such-view"])
def test_api_paths_keep_the_json_error_even_for_a_browser(client: TestClient, path: str) -> None:
    response = client.get(path, headers={**BROWSER, "X-Requested-With": "NotesMCP"})
    assert response.status_code == 404
    assert response.json()["code"] == "route_not_found"


def test_a_program_asking_for_json_keeps_the_json_error(client: TestClient) -> None:
    response = client.get("/no-such-page", headers={"Accept": "application/json"})
    assert response.status_code == 404
    assert response.json()["code"] == "route_not_found"


def test_the_path_in_the_page_is_escaped(client: TestClient) -> None:
    response = client.get("/<b>x</b>", headers=BROWSER)
    assert response.status_code == 404
    assert "<b>x</b>" not in response.text
