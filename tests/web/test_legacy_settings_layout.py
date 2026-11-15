"""Access control, API keys and master key pages share the app shell and its design tokens."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[2] / "src/notesmcp/web/templates/settings"
PAGES = ["/settings/security", "/settings/security/api-keys", "/settings/security/master-key"]
LEGACY = ["_error", "_saved", "api_keys", "master_key", "security"]


@pytest.mark.parametrize("path", PAGES)
def test_pages_render_inside_the_shell(authed_client, path: str) -> None:  # type: ignore[no-untyped-def]
    r = authed_client.get(path)
    assert r.status_code == 200
    assert 'class="legacy-page"' in r.text
    assert "/static/ds.css" in r.text and "/static/app.css" not in r.text
    assert 'aria-current="page"' in r.text


@pytest.mark.parametrize("path", PAGES)
def test_stylesheet_is_cache_busted(authed_client, path: str) -> None:  # type: ignore[no-untyped-def]
    assert re.search(r"/static/ds\.css\?v=\d+", authed_client.get(path).text)


@pytest.mark.parametrize("name", LEGACY)
def test_templates_extend_the_shell(name: str) -> None:
    text = (TEMPLATES / f"{name}.html").read_text(encoding="utf-8")
    assert '{% extends "shell.html" %}' in text
    assert '{% extends "base.html" %}' not in text


@pytest.mark.parametrize("name", LEGACY)
def test_no_reveal_animation_that_hides_content(name: str) -> None:
    text = (TEMPLATES / f"{name}.html").read_text(encoding="utf-8")
    assert "sectionIn" not in text
    assert "247,181,0" not in text


def test_api_key_form_does_not_borrow_the_input_style() -> None:
    text = (TEMPLATES / "api_keys.html").read_text(encoding="utf-8")
    assert 'class="field"' not in text and "mint-field" in text
