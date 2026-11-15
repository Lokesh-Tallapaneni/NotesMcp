"""Shared HTML page rendering: the template call and the asset cache-buster."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from veloce import Request, Response

from notesmcp.web import state as app_state

_STATIC = Path(__file__).resolve().parent.parent / "static"
_ASSETS = (
    "ds.css",
    "ds.js",
    "tasks.js",
    "today.js",
    "lists.js",
    "insights.js",
    "project.js",
    "admin.js",
    "graph.js",
    "item.js",
    "misc.js",
    "settings.js",
)


def _asset_version() -> str:
    """Changes whenever a page asset changes, so the 1 h static cache never serves a stale one."""
    return str(int(max((_STATIC / name).stat().st_mtime for name in _ASSETS)))


class _LazyAssetVersion:
    """Renders as the current asset version, so any template can cache-bust without a context entry."""

    def __str__(self) -> str:
        return _asset_version()


ASSET_VERSION = _LazyAssetVersion()


def render_page(request: Request, template: str, title: str, nav: str, **extra: Any) -> Response:
    """Render a page shell; every number on it is fetched from the JSON API."""
    resp: Response = app_state.templates(request).TemplateResponse(
        template,
        {"request": request, "view_title": title, "nav": nav, "asset_v": _asset_version(), **extra},
    )
    return resp
