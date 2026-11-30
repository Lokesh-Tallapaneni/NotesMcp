"""Shared HTML page rendering: the template call and the asset cache-buster."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from veloce import Request, Response

from notesmcp.web import state as app_state

_STATIC = Path(__file__).resolve().parent.parent / "static"
_ASSET_SUFFIXES = frozenset({".js", ".css"})


_MEMO_SECS = 1.0
_memo: tuple[float, str] | None = None


def _asset_version() -> str:
    """Changes whenever a page asset changes, so the 1 h static cache never serves a stale one.

    A page names the version about twenty times, so it is read once a second, not once per use.
    """
    global _memo
    now = time.monotonic()
    if _memo is not None and now - _memo[0] < _MEMO_SECS:
        return _memo[1]
    version = str(
        int(
            max(
                p.stat().st_mtime
                for p in _STATIC.iterdir()
                if p.is_file() and p.suffix in _ASSET_SUFFIXES
            )
        )
    )
    _memo = (now, version)
    return version


class _LazyAssetVersion:
    """Renders as the current asset version, so any template can cache-bust without context."""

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
