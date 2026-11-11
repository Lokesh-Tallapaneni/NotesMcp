"""Editor's console — the ranked, filterable, keyboard-driven triage view.

Also mounts the right-hand inspector fragment and the command-palette feed
that back the same page.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode

from veloce import APIRouter, Depends, JSONResponse, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.core.models import ItemQuery
from notesmcp.web.deps import WriteService, get_service
from notesmcp.web.ranking import (
    SummaryCache,
    _console_scope_items,
    _console_scope_summaries,
    _rank_score,
)

router = APIRouter(tags=["console"])

# Threshold for the console truncation banner. Ranking scope helpers cap
# individual queries at 100-2000 items; 200 is the smallest cap for
# scoped queries (ready/stale/doing/new), so any scope returning at
# least this many rows might have hit its ceiling. Heuristic — the
# banner is warn-not-fail; a false positive on workspaces sitting exactly
# at the cap is acceptable.
_CONSOLE_TRUNCATION_HINT = 200

# Page size for the console rows. The whole scope's items are loaded (up
# to the scope-specific ceiling in _console_scope_items) and ranked, then
# a window is sliced. "Load more" navigates to ?offset=+PAGE, so the
# window grows in the user's history — not a JS-append pattern. Kept in
# line with _CONSOLE_TRUNCATION_HINT so the truncation banner and the
# Load-more window sit at the same threshold.
_CONSOLE_PAGE_SIZE = 200
_DATE_VIEW_LIMIT = 500


def _get_summary_cache(request: Request) -> SummaryCache:
    """Return the per-app summary cache, lazy-created on first console hit.

    Kept on ``app.state`` so tests that spin up a fresh app get a fresh
    cache; concurrent apps in the same process (rare, mostly tests) don't
    share summaries.
    """
    cache: SummaryCache | None = getattr(request.app.state, "console_summary_cache", None)
    if cache is None:
        cache = {}
        request.app.state.console_summary_cache = cache
    return cache


@router.get("/console")
async def console(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
    scope: str = "today",
    source: str | None = None,
    project_id: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    sort: str = "rank",
    date: str | None = None,
    offset: int = 0,
) -> Response:
    """Editor's console: full-bleed page with own topbar, KPI rail, ranked rows, drawer."""
    now = datetime.now(UTC)
    # Date navigator — only meaningful on the default scope. Filters items
    # whose due_at falls on the picked calendar date (UTC-day). Selector
    # renders a prev/today/next strip above the list.
    date_filter: datetime | None = None
    if scope == "today" and date:
        try:
            date_filter = datetime.fromisoformat(date).replace(tzinfo=UTC)
        except ValueError:
            date_filter = None

    if date_filter is not None:
        day_start = date_filter.replace(hour=0, minute=0, second=0, microsecond=0)
        items = await svc.find_items(
            ItemQuery(
                is_task=True,
                include_snoozed=True,
                due_after=day_start,
                due_before=day_start + timedelta(days=1),
                order_by="due",
                order="asc",
                limit=_DATE_VIEW_LIMIT,
            ),
            source=source,
        )
    else:
        items = await _console_scope_items(
            svc, scope, source=source, project_id=project_id, tag=tag, q=q
        )
    # Attach the rank score so the template can render it without
    # re-computing per row and so we can sort on it here.
    projects = await svc.list_projects(source=source)
    proj_names = {p.id: p.name for p in projects}
    ranked = [(_rank_score(it, now), it) for it in items]
    if sort == "rank":
        ranked.sort(key=lambda pair: (-pair[0], pair[1].id))
    # Paginate the ranked view. Load-more navigates to ?offset=+PAGE, so
    # the browser history carries the position; no JS append needed.
    offset = max(0, offset)
    ranked_window = ranked[offset : offset + _CONSOLE_PAGE_SIZE]
    rows = [
        {
            "rank": r,
            "item": it,
            "project_name": proj_names.get(it.project_id) if it.project_id else None,
        }
        for r, it in ranked_window
    ]
    tags = await svc.list_tags()
    # Only surface configured sources — the rail should reflect what the user
    # actually connected, not the full catalogue of what could be.
    _all_sources = await svc.list_sources() if isinstance(svc, AggregatorService) else []
    sources = [s for s in _all_sources if not s.unconfigured]
    summaries = await _console_scope_summaries(svc, source, now, cache=_get_summary_cache(request))
    project_name = None
    if project_id:
        for p in projects:
            if p.id == project_id:
                project_name = p.name
                break
    # Two truncation signals:
    #   * has_more_in_window — offset+PAGE < len(ranked); the current
    #     scope has items past this page, and Load-more can fetch them
    #     without re-hitting the scope's underlying cap.
    #   * scope_hit_ceiling — heuristic from _CONSOLE_TRUNCATION_HINT;
    #     the scope loader itself may have clipped. Load-more still
    #     helps here up to the loader's cap.
    total_ranked = len(ranked)
    has_more_in_window = offset + _CONSOLE_PAGE_SIZE < total_ranked
    scope_hit_ceiling = total_ranked >= _CONSOLE_TRUNCATION_HINT
    truncated_console = has_more_in_window or scope_hit_ceiling
    next_offset = offset + _CONSOLE_PAGE_SIZE if has_more_in_window else None
    resp: Response = request.app.state.templates.TemplateResponse(
        "console.html",
        {
            "view_title": "Console",
            "active_scope": scope,
            "active_source": source,
            "active_project": project_id,
            "active_project_name": project_name,
            "active_tag": tag,
            "active_date": date_filter.date().isoformat() if date_filter else None,
            "today_iso": now.date().isoformat(),
            "query_text": q or "",
            "rows": rows,
            "row_count": len(rows),
            "offset": offset,
            "total_ranked": total_ranked,
            "next_offset": next_offset,
            "page_size": _CONSOLE_PAGE_SIZE,
            "truncated": truncated_console,
            "scope_hit_ceiling": scope_hit_ceiling,
            "projects": projects,
            "tags": tags,
            "sources": sources,
            "summaries": summaries,
            "now_iso": now.isoformat(),
        },
    )
    return resp


@router.get("/api/cmdk")
async def api_cmdk(
    svc: Annotated[WriteService, Depends(get_service)],
    q: str = "",
) -> Response:
    """Global command palette feed — jump-to-anywhere for the whole app.

    Query prefixes:
        #tag           → tag by name
        project:foo    → project by name
        source:github  → source (aggregator only)
        scope:today    → console scope
        (bare text)    → item titles via search()
    Returns {items: [{kind, label, sub, href}, ...]} capped at ~30.
    """
    q = (q or "").strip()
    items: list[dict[str, str]] = []

    # Query-syntax power-ups — recognise `due:X`, `done:yes|no`, `is:doing|snoozed`,
    # `updated:<=Nd` and offer a synthetic "run in console" entry at the top.
    syntax_kws = ("due:", "done:", "is:", "updated:", "assigned:")
    if any(tok in q.lower() for tok in syntax_kws):
        # Map recognised prefixes to a console scope + free-text query.
        scope = "today"
        ql = q.lower()
        if "is:doing" in ql:
            scope = "doing"
        elif "is:snoozed" in ql:
            scope = "snoozed"
        elif "is:stale" in ql:
            scope = "stale"
        elif "done:no" in ql or "done:false" in ql:
            scope = "ready"
        elif "assigned:me" in ql:
            scope = "assigned"
        elif "updated:" in ql:
            scope = "recent"
        elif "due:today" in ql or "due:overdue" in ql or "due:<0" in ql:
            scope = "today"
        items.append(
            {
                "kind": "run",
                "label": f"Open in console: {q}",
                "sub": f"scope={scope}",
                "href": "/console?" + urlencode({"scope": scope, "q": q}),
            }
        )

    # Scope shortcuts always available first
    scopes = [
        ("today", "Today", "/console?scope=today"),
        ("doing", "Doing", "/console?scope=doing"),
        ("ready", "Ready to work", "/console?scope=ready"),
        ("inbox", "Inbox", "/console?scope=inbox"),
        ("snoozed", "Snoozed", "/console?scope=snoozed"),
        ("stale", "Stale", "/console?scope=stale"),
        ("recent", "Recent", "/console?scope=recent"),
        ("assigned", "Assigned to me", "/console?scope=assigned"),
        ("dashboard", "Dashboard", "/dashboard"),
        ("tree", "Tree", "/tree"),
        ("map", "Map", "/map"),
        ("search", "Search", "/search"),
        ("settings", "Settings", "/settings"),
    ]
    ql = q.lower()
    for _, label, href in scopes:
        if not q or ql in label.lower():
            items.append({"kind": "scope", "label": label, "sub": "", "href": href})

    # Tag lookup — `#foo` or bare match
    if q.startswith("#"):
        frag = q[1:].lower()
        for t in await svc.list_tags():
            if frag in t.name.lower():
                items.append(
                    {"kind": "tag", "label": "#" + t.name, "sub": "", "href": f"/tag/{t.name}"}
                )
    # Project lookup — `project:foo` or bare match against project name
    elif q.lower().startswith("project:"):
        frag = q.split(":", 1)[1].strip().lower()
        for p in await svc.list_projects():
            if not frag or frag in p.name.lower():
                items.append(
                    {"kind": "project", "label": p.name, "sub": "", "href": f"/project/{p.id}"}
                )
    # Source lookup
    elif q.lower().startswith("source:") and isinstance(svc, AggregatorService):
        frag = q.split(":", 1)[1].strip().lower()
        for s in await svc.list_sources():
            if s.unconfigured:
                continue
            if not frag or frag in s.name.lower():
                items.append(
                    {"kind": "source", "label": s.name, "sub": "", "href": f"/source/{s.name}"}
                )
    else:
        # Bare text — items by title
        if q:
            for it in list(await svc.search(q, limit=15))[:15]:
                items.append(
                    {
                        "kind": "item",
                        "label": it.title,
                        "sub": it.source,
                        "href": f"/item/{it.id}",
                    }
                )
            # Also match projects/tags by substring so a bare query surfaces facets
            for p in await svc.list_projects():
                if ql in p.name.lower():
                    items.append(
                        {
                            "kind": "project",
                            "label": p.name,
                            "sub": "",
                            "href": f"/project/{p.id}",
                        }
                    )
            for t in await svc.list_tags():
                if ql in t.name.lower():
                    items.append(
                        {
                            "kind": "tag",
                            "label": "#" + t.name,
                            "sub": "",
                            "href": f"/tag/{t.name}",
                        }
                    )

    # De-dupe by (kind, href), preserving order; cap
    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, str]] = []
    for entry in items:
        key = (entry["kind"], entry["href"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(entry)
        if len(deduped) >= 30:
            break
    return JSONResponse({"items": deduped})


@router.get("/console/inspector/{item_id}")
async def console_inspector(
    request: Request,
    item_id: str,
    svc: Annotated[WriteService, Depends(get_service)],
) -> Response:
    """HTML fragment for the right-hand drawer — fetched on row click."""
    from notesmcp.web.markdown import render_markdown

    view = await svc.get_item(item_id)  # type: ignore[arg-type]
    if isinstance(svc, AggregatorService):
        raw = await svc.cache.get_item_row(item_id)
        links = await svc.list_links(item_id)
    else:
        raw = None
        links = {"outgoing": [], "incoming": []}
    source_name = str(raw.get("source") or "local") if raw else "local"
    external_url = str(raw.get("external_url") or "") if raw else ""
    resp: Response = request.app.state.templates.TemplateResponse(
        "_console_inspector.html",
        {
            "item": view.item,
            "project_name": view.project_name,
            "tag_names": view.tag_names,
            "blockers": view.blockers,
            "blocked_by": view.blocked_by,
            "rendered_body": render_markdown(view.item.body),
            "links": links,
            "source": source_name,
            "external_url": external_url,
            "now_iso": datetime.now(UTC).isoformat(),
        },
    )
    return resp


__all__ = ["router"]
