"""Templates are compiled at startup, so the first request for a page never reads one from disk."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from veloce import Jinja2Templates

from notesmcp.web.app import _TEMPLATES_DIR, warm_templates


def test_every_template_is_compiled_and_cached_at_startup() -> None:
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
    names = templates.env.list_templates(extensions=["html"])
    assert names
    assert warm_templates(templates) == len(names)
    assert len(templates.env.cache) == len(names)


def test_a_template_that_does_not_compile_is_logged_and_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "good.html").write_text("<p>{{ 1 + 1 }}</p>", encoding="utf-8")
    (tmp_path / "broken.html").write_text("{% if %}", encoding="utf-8")
    templates = Jinja2Templates(directory=str(tmp_path))
    with caplog.at_level(logging.ERROR, logger="notesmcp.web.app"):
        assert warm_templates(templates) == 1
    assert [r.template for r in caplog.records if r.levelno == logging.ERROR] == ["broken.html"]


def test_a_warmed_template_renders_without_reading_its_file() -> None:
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
    templates.env.auto_reload = False  # as in production: no re-check of the file on each render
    warm_templates(templates)
    loader = templates.env.loader
    assert loader is not None
    reads: list[str] = []
    original = loader.get_source
    loader.get_source = lambda env, name: (reads.append(name), original(env, name))[1]  # type: ignore[method-assign]
    try:
        templates.get_template("shell.html")
    finally:
        loader.get_source = original  # type: ignore[method-assign]
    assert reads == []
