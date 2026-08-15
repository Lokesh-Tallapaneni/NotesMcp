"""Per-item detail page and the redirect shims that funnel every list view into /console."""

from __future__ import annotations

import json
import logging
from typing import Any

from veloce import RedirectResponse, Request, Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.models import LinkType
from notesmcp.web.guards import WriteService

logger = logging.getLogger(__name__)


def _console_redirect(
    scope: str = "today",
    *,
    source: str | None = None,
    project_id: str | None = None,
    tag: str | None = None,
    q: str | None = None,
) -> RedirectResponse:
    """All list views funnel into /console — one triage interaction model."""
    params = [f"scope={scope}"]
    if source:
        params.append(f"source={source}")
    if project_id:
        params.append(f"project_id={project_id}")
    if tag:
        params.append(f"tag={tag}")
    if q:
        params.append(f"q={q}")
    return RedirectResponse("/console?" + "&".join(params), status_code=307)


def register(app: Veloce) -> None:
    """Mount ``/item/{id}`` and the list-view redirect shims on ``app``."""
    svc: WriteService = app.state.service
    templates = app.state.templates

    @app.get("/today")
    async def _today(request: Request, source: str | None = None) -> RedirectResponse:
        return _console_redirect("today", source=source)

    @app.get("/inbox")
    async def _inbox(request: Request, source: str | None = None) -> RedirectResponse:
        return _console_redirect("inbox", source=source)

    @app.get("/project/{project_id}")
    async def _project(
        request: Request, project_id: str, source: str | None = None
    ) -> RedirectResponse:
        return _console_redirect("today", project_id=project_id, source=source)

    @app.get("/tag/{name}")
    async def _tag(
        request: Request, name: str, source: str | None = None
    ) -> RedirectResponse:
        return _console_redirect("today", tag=name, source=source)

    @app.get("/search")
    async def _search(request: Request, q: str = "", source: str | None = None):  # type: ignore[no-untyped-def]
        """Search is the console with a query bound. Redirect for consistency.

        Users get the rank column, filter chips, drawer, keyboard nav, and the
        KPI rail for free — one view, one interaction model. The old /search
        view rendering index.html is retired to avoid two ways to do the same
        thing.
        """
        target = "/console?scope=today"
        if q:
            target += f"&q={q}"
        if source:
            target += f"&source={source}"
        return RedirectResponse(target, status_code=307)

    @app.get("/source/{name}")
    async def _source_page(request: Request, name: str) -> RedirectResponse:
        """Source-scoped view is the console with the source filter bound."""
        return _console_redirect("today", source=name)

    @app.get("/item/{item_id}")
    async def _item_page(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        from notesmcp.web.markdown import render_markdown

        view = await svc.get_item(item_id)  # type: ignore[arg-type]
        if isinstance(svc, AggregatorService):
            links = await svc.list_links(item_id)
            raw = await svc.cache.get_item_raw(item_id)
        else:
            links = {"outgoing": [], "incoming": []}
            raw = None
        source = str(raw.get("source") or "local") if raw else "local"
        external_url = str(raw.get("external_url") or "") if raw else ""
        meta: dict[str, Any] = {}
        if raw and raw.get("raw_payload"):
            try:
                parsed = json.loads(str(raw["raw_payload"]))
                if isinstance(parsed, dict):
                    meta = parsed
            except json.JSONDecodeError:
                logger.warning("item_raw_payload_invalid_json", extra={"item_id": item_id})
        return templates.TemplateResponse(
            "item.html",
            {
                "item": view.item,
                "project_name": view.project_name,
                "tag_names": view.tag_names,
                "blockers": view.blockers,
                "blocked_by": view.blocked_by,
                "rendered_body": render_markdown(view.item.body),
                "links": links,
                "link_types": list(LinkType),
                "source": source,
                "external_url": external_url,
                "meta": meta,
            },
        )


__all__ = ["register"]
