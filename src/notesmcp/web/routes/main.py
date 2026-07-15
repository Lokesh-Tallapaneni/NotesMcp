"""Pre-existing dashboard and API routes — extracted from web/app.py.

Import-only module: defines handlers and exposes a single ``register(app)``
function that mounts them on the Veloce app. No behavior changes; this is a
structural split to keep web/app.py focused on assembly.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from veloce import (
    JSONResponse,
    RedirectResponse,
    Request,
    Response,
    StreamingResponse,
    Veloce,
)

from notesmcp.aggregator.service import MAX_SSE_SUBSCRIBERS, AggregatorService
from notesmcp.core.models import DEFAULT_LINK_TYPE, ItemQuery, LinkType
from notesmcp.serialization import serialize_source_card
from notesmcp.web.dashboard import DashboardService
from notesmcp.web.guards import WriteService, require_aggregator, require_source


def _sniff_image_type(data: bytes) -> str | None:
    """Return an image/* content-type for known magic bytes; None otherwise.

    Deliberately omits SVG. SVG payloads served same-origin are an XSS vector
    (inline ``<script>`` runs when the URL is opened directly or embedded via
    ``<object>``), and any Azure-write-capable user can upload one. Treat
    unrecognised payloads as ``application/octet-stream``.
    """
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


# Querystring params we allow to round-trip from the description-rewritten URL
# back to the Azure attachment endpoint. Anything else gets stripped to avoid
# reflecting attacker-controlled data into the response.
_AZURE_ATTACHMENT_QS_WHITELIST: frozenset[str] = frozenset({"fileName", "download"})


logger = logging.getLogger(__name__)

# SSE heartbeat cadence — keepalives below typical proxy idle timeouts.
SSE_HEARTBEAT_SECS = 30.0

# Hard cap on webhook POST body size. Real issue/PR events sit well under
# 100 KB; 1 MiB leaves headroom for unusually large payloads while bounding
# the work a single sender can push through HMAC verification.
WEBHOOK_MAX_BODY_BYTES = 1_048_576

# In-memory de-dup for webhook delivery IDs — bounds accidental (client retry)
# and adversarial replays of captured HMAC-valid payloads. Dict-with-True-vals
# to lean on insertion-ordered semantics for an approximate LRU: when the size
# exceeds the cap we drop the OLDEST half rather than clear-all, so recent
# replays still get blocked. Personal-scale single-process; a multi-worker
# rollout should replace with a shared store (Redis, small SQLite table).
_WEBHOOK_DELIVERY_SEEN: dict[str, bool] = {}
_WEBHOOK_DELIVERY_CAP: Final[int] = 4096

# Concurrency cap on background tasks fanned out by _spawn_bg (sync-all,
# webhook-triggered syncs, dashboard on-access kicks). A burst of provider
# webhooks would otherwise create one task per delivery with no ceiling —
# gate acquisition inside the wrapped coroutine keeps the fleet bounded
# without stalling the request that scheduled it.
_BG_CONCURRENCY: Final[int] = 8


def register(app: Veloce) -> None:
    """Mount the dashboard pages and the remaining (non-MCP) API routes on `app`.

    The 10 dual-exposed item/link operations moved to ``notesmcp.operations.*``
    and are now wired by ``notesmcp.registry.mount_all``. This module owns the
    UI views, the form-style link endpoints, the source / webhook / SSE
    routes, and the dashboard-sync action.
    """
    svc: WriteService = app.state.service
    _register_ui_routes(app, svc)


def _register_ui_routes(app: Veloce, svc: WriteService) -> None:
    templates = app.state.templates

    @app.get("/")
    async def _root() -> RedirectResponse:
        return RedirectResponse("/today", status_code=307)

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

    @app.post("/api/items/{item_id}/links")
    async def _add_link(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        from notesmcp.operations.links import link_items

        agg = require_aggregator(svc, what="links")
        form = await request.form()
        await link_items(
            agg,
            from_item_id=item_id,
            to_item_id=str(form.get("to_item_id") or "").strip(),
            link_type=str(form.get("link_type") or DEFAULT_LINK_TYPE.value),
        )
        return RedirectResponse(f"/item/{item_id}", status_code=303)

    @app.post("/api/items/{item_id}/links/remove")
    async def _remove_link(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        from notesmcp.operations.links import unlink_items

        agg = require_aggregator(svc, what="links")
        form = await request.form()
        await unlink_items(
            agg,
            from_item_id=item_id,
            to_item_id=str(form.get("to_item_id") or "").strip(),
            link_type=str(form.get("link_type") or DEFAULT_LINK_TYPE.value),
        )
        return RedirectResponse(f"/item/{item_id}", status_code=303)

    async def _tag_id_for(name: str) -> str | None:
        """Resolve a tag name to its id, or None if unknown."""
        for t in await svc.list_tags():
            if t.name == name:
                return t.id
        return None

    async def _console_scope_items(
        scope: str, *, source: str | None, project_id: str | None, tag: str | None, q: str | None
    ) -> list[Any]:
        """Resolve the (scope + filter) → item list."""
        if q:
            return list(await svc.search(q, limit=1000, source=source))
        if project_id:
            return list(
                await svc.find_items(
                    ItemQuery(project_id=project_id, limit=1000),  # type: ignore[arg-type]
                    source=source,
                )
            )
        if tag:
            tag_map = {t.name: t.id for t in await svc.list_tags()}
            if tag not in tag_map:
                return []
            return list(
                await svc.find_items(
                    ItemQuery(tag_ids=frozenset([tag_map[tag]]), limit=1000), source=source
                )
            )
        if scope == "ready":
            return list(await svc.ready_to_work(limit=200, source=source))
        if scope == "inbox":
            return list(await svc.inbox(source=source))
        if scope == "stale":
            return list(await svc.stale_open_tasks(14, limit=200, source=source))
        if scope == "assigned" and isinstance(svc, AggregatorService):
            return list(await svc.find_assigned_to_me(source=source))
        if scope == "doing":
            # Convention: items carrying a "#doing" tag are actively WIP.
            # Zero-schema-change signal — the dev tags a row `doing`
            # (via agent, MCP tool, or the drawer action once added) and it
            # shows up here. Absent tag → empty scope, not an error.
            tag_id = await _tag_id_for("doing")
            if tag_id is None:
                return []
            return list(
                await svc.find_items(
                    ItemQuery(tag_ids=frozenset([tag_id]), done=False, limit=200),  # type: ignore[list-item]
                    source=source,
                )
            )
        if scope == "snoozed":
            all_open = await svc.find_items(
                ItemQuery(done=False, include_snoozed=True, limit=2000), source=source
            )
            return [i for i in all_open if i.snoozed_until is not None]
        if scope == "recent":
            # 48h of updates — "what did I just touch". Ordered newest-first
            # already by the service; take top N.
            since = datetime.now(UTC) - timedelta(days=2)
            recent = await svc.find_items(
                ItemQuery(order_by="updated", order="desc", limit=100), source=source
            )
            return [
                i for i in recent
                if (i.updated_at if i.updated_at.tzinfo else i.updated_at.replace(tzinfo=UTC))
                >= since
            ]
        if scope == "open":
            # Every open task, no matter how blocked or due-less. The broadest
            # "what have I got to do" scope; unlike `ready` it doesn't filter
            # by unblocked, unlike `today` it doesn't filter by due date.
            return list(
                await svc.find_items(
                    ItemQuery(is_task=True, done=False, order_by="updated",
                              order="desc", limit=500),
                    source=source,
                )
            )
        if scope == "new":
            # Items created in the trailing 48h — "what showed up recently".
            since = datetime.now(UTC) - timedelta(days=2)
            fresh = await svc.find_items(
                ItemQuery(order_by="created", order="desc", limit=200), source=source
            )
            return [
                i for i in fresh
                if (i.created_at if i.created_at.tzinfo else i.created_at.replace(tzinfo=UTC))
                >= since
            ]
        # default = today: overdue first, then due today
        buckets = await svc.today(source=source)
        return list(buckets.overdue) + list(buckets.due_today)

    # Tiny in-process memoize for the KPI-rail summaries — /console is the
    # hottest render path and the 10 scope queries add up on every reload.
    # Bucketed by 30s so live-typing in the search palette stays snappy but a
    # freshly-created item is visible within a minute.
    _SUMMARY_TTL_SECS: Final[int] = 30
    _summary_cache: dict[str | None, tuple[float, dict[str, dict[str, Any]]]] = {}

    async def _console_scope_summaries(
        source: str | None, now: datetime
    ) -> dict[str, dict[str, Any]]:
        """Per-scope {count, spark} for the KPI rail — one page-load cost.

        `spark` is a 7-slot list of item counts bucketed by ``updated_at`` day,
        oldest-first. If a scope is empty, `spark` is seven zeros — the SVG
        still renders a flat baseline, so the visual weight of the rail stays
        consistent whether the system is quiet or noisy.

        The 10 scope helpers run in PARALLEL via `asyncio.gather` (each is
        one DB round-trip). Result is cached for 30s per source-filter so a
        page reload doesn't re-fan the 10 queries.
        """
        cached = _summary_cache.get(source)
        mono = now.timestamp()
        if cached is not None and (mono - cached[0]) < _SUMMARY_TTL_SECS:
            return cached[1]

        async def _generic(sc: str) -> list[Any]:
            return await _console_scope_items(
                sc, source=source, project_id=None, tag=None, q=None
            )

        today_task = asyncio.create_task(svc.today(source=source))
        doing_t = asyncio.create_task(_generic("doing"))
        snoozed_t = asyncio.create_task(_generic("snoozed"))
        recent_t = asyncio.create_task(_generic("recent"))
        open_t = asyncio.create_task(_generic("open"))
        new_t = asyncio.create_task(_generic("new"))
        ready_t = asyncio.create_task(svc.ready_to_work(limit=500, source=source))
        inbox_t = asyncio.create_task(svc.inbox(source=source))
        stale_t = asyncio.create_task(svc.stale_open_tasks(14, limit=500, source=source))
        assigned_t = (
            asyncio.create_task(svc.find_assigned_to_me(source=source))
            if isinstance(svc, AggregatorService)
            else None
        )

        buckets = await today_task
        per_scope_items: dict[str, list[Any]] = {
            "today": list(buckets.overdue) + list(buckets.due_today),
            "doing": await doing_t,
            "ready": list(await ready_t),
            "inbox": list(await inbox_t),
            "open": await open_t,
            "new": await new_t,
            "snoozed": await snoozed_t,
            "stale": list(await stale_t),
            "recent": await recent_t,
            "assigned": list(await assigned_t) if assigned_t is not None else [],
        }
        result = {
            k: {"count": len(v), "spark": _spark_bins(v, now)}
            for k, v in per_scope_items.items()
        }
        _summary_cache[source] = (mono, result)
        return result

    def _rank_score(item: Any, now: datetime) -> int:
        """Sort key for the rank column — 'why is this row at the top?'.

        Overdue dominates (up to 100), then due-soon, then stale-penalty.
        Done items drop to 0. Formula printed in the rank tooltip so a user
        can see WHY without opening the drawer.
        """
        if item.done:
            return 0
        s = 0
        if item.due_at is not None:
            due = item.due_at if item.due_at.tzinfo else item.due_at.replace(tzinfo=UTC)
            d = (due - now).days
            if d < 0:
                s += min(100, -d * 20)
            elif d == 0:
                s += 60
            elif d <= 3:
                s += 30
            elif d <= 7:
                s += 10
        updated = item.updated_at if item.updated_at.tzinfo else item.updated_at.replace(tzinfo=UTC)
        stale_days = (now - updated).days
        if stale_days > 14:
            s += min(30, ((stale_days - 14) // 7) * 10)
        return max(0, s)

    def _spark_bins(items: list[Any], now: datetime, days: int = 7) -> list[int]:
        """Bucket item.updated_at over the trailing `days` days into a sparkline."""
        bins = [0] * days
        for it in items:
            u = it.updated_at
            if u is None:
                continue
            u = u if u.tzinfo else u.replace(tzinfo=UTC)
            age = (now - u).days
            if 0 <= age < days:
                bins[days - 1 - age] += 1
        return bins

    @app.get("/console")
    async def _console(  # type: ignore[no-untyped-def]
        request: Request,
        scope: str = "today",
        source: str | None = None,
        project_id: str | None = None,
        tag: str | None = None,
        q: str | None = None,
        sort: str = "rank",
        date: str | None = None,
    ):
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
            # Pull a wider set (any item with a due_at) and filter to this day.
            candidates = await svc.find_items(
                ItemQuery(is_task=True, limit=5000, include_snoozed=True),
                source=source,
            )
            target_date = date_filter.date()
            items = [
                it for it in candidates
                if it.due_at is not None
                and (it.due_at if it.due_at.tzinfo else it.due_at.replace(tzinfo=UTC)).date()
                == target_date
            ]
        else:
            items = await _console_scope_items(
                scope, source=source, project_id=project_id, tag=tag, q=q
            )
        # Attach the rank score so the template can render it without
        # re-computing per row and so we can sort on it here.
        projects = await svc.list_projects(source=source)
        proj_names = {p.id: p.name for p in projects}
        ranked = [(_rank_score(it, now), it) for it in items]
        if sort == "rank":
            ranked.sort(key=lambda pair: (-pair[0], pair[1].id))
        rows = [
            {
                "rank": r,
                "item": it,
                "project_name": proj_names.get(it.project_id) if it.project_id else None,
            }
            for r, it in ranked
        ]
        tags = await svc.list_tags()
        # Only surface configured sources — the rail should reflect what the
        # user actually connected, not the full catalogue of what could be.
        _all_sources = (
            await svc.list_sources() if isinstance(svc, AggregatorService) else []
        )
        sources = [s for s in _all_sources if not s.unconfigured]
        summaries = await _console_scope_summaries(source, now)
        project_name = None
        if project_id:
            for p in projects:
                if p.id == project_id:
                    project_name = p.name
                    break
        return templates.TemplateResponse(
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
                "projects": projects,
                "tags": tags,
                "sources": sources,
                "summaries": summaries,
                "now_iso": now.isoformat(),
            },
        )

    @app.get("/api/backend/status")
    async def _api_backend_status() -> Response:
        """Compact sync-status feed for the header icon on every page.

        Returns:
          state: 'ok' | 'syncing' | 'stale' | 'error' | 'local'
          label: short human string ("Local · no sync needed", "Stale",
                 "Check failed · KeyError", "Synced 3m ago")
          detail: longer label for the tooltip
        """
        ds: DashboardService = app.state.dashboard
        view = await ds.build_view(source_filter=None)
        bk = view.backend
        if bk.error_class:
            state, label = "error", f"Check failed · {bk.error_class}"
        elif not bk.is_remote:
            state, label = "local", "Local · no sync needed"
        elif bk.syncing:
            state, label = "syncing", "Syncing"
        elif bk.is_stale:
            state, label = "stale", "Stale · data is old"
        else:
            state = "ok"
            label = (
                f"Synced {bk.last_sync_age_label} ago" if bk.last_sync_age_label else "Synced"
            )
        return JSONResponse(
            {
                "state": state,
                "label": label,
                "detail": bk.identity_label or bk.backend,
                "last_sync_age": bk.last_sync_age_label,
            }
        )

    @app.get("/api/cmdk")
    async def _api_cmdk(request: Request, q: str = "") -> Response:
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
                    "href": f"/console?scope={scope}&q={q}",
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

    @app.get("/console/inspector/{item_id}")
    async def _console_inspector(request: Request, item_id: str):  # type: ignore[no-untyped-def]
        """HTML fragment for the right-hand drawer — fetched on row click."""
        from notesmcp.web.markdown import render_markdown

        view = await svc.get_item(item_id)  # type: ignore[arg-type]
        if isinstance(svc, AggregatorService):
            raw = await svc.cache.get_item_raw(item_id)
            links = await svc.list_links(item_id)
        else:
            raw = None
            links = {"outgoing": [], "incoming": []}
        source_name = str(raw.get("source") or "local") if raw else "local"
        external_url = str(raw.get("external_url") or "") if raw else ""
        return templates.TemplateResponse(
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

    @app.get("/dashboard")
    async def _dashboard(request: Request, source: str | None = None):  # type: ignore[no-untyped-def]
        ds: DashboardService = app.state.dashboard
        view = await ds.build_view(source_filter=source)
        mk_obj = getattr(app.state, "master_key", None)
        return templates.TemplateResponse(
            "dashboard.html",
            {
                "view_title": "Dashboard",
                "view": view,
                "active_source": source,
                "master_key_source": getattr(mk_obj, "source", None),
                "master_key_path": str(getattr(mk_obj, "path", "") or ""),
            },
        )

    # Semaphore shared by every _spawn_bg call in this app. Lives on app.state
    # so tests + multiple registrations don't step on each other.
    if not hasattr(app.state, "_bg_semaphore"):
        app.state._bg_semaphore = asyncio.Semaphore(_BG_CONCURRENCY)

    def _spawn_bg(coro: Any) -> None:
        async def _gated() -> None:
            async with app.state._bg_semaphore:
                await coro

        task = asyncio.create_task(_gated())
        bg: set[asyncio.Task[Any]] = app.state.bg_tasks
        bg.add(task)
        task.add_done_callback(bg.discard)
        # Surface failed background work — sync-all, webhook sync, dashboard
        # kick — that would otherwise disappear silently. Cancellation on
        # shutdown is not an error path.
        def _log_task_exception(t: asyncio.Task[Any]) -> None:
            if t.cancelled():
                return
            exc = t.exception()
            if exc is not None:
                logger.error(
                    "bg_task_failed",
                    extra={"exc_class": type(exc).__name__, "task": t.get_name()},
                    exc_info=exc,
                )

        task.add_done_callback(_log_task_exception)

    @app.post("/api/dashboard/sync")
    async def _dashboard_sync() -> Response:
        # ItemService keeps the not_remote 400 + lock semantics; AggregatorService
        # fans out via sync_all(). Wire format diverges per branch by design.
        if isinstance(svc, AggregatorService):
            _spawn_bg(svc.sync_all())
            return Response(status_code=202)
        ds: DashboardService = app.state.dashboard
        info = await svc.backend_info()
        if not info["is_remote"]:
            return JSONResponse(
                {
                    "code": "not_remote",
                    "message": f"backend {info['backend']} has no remote to sync",
                },
                status_code=400,
            )
        scheduled = ds.schedule_sync()
        return Response(status_code=202 if scheduled else 200)

    @app.get("/api/sources")
    async def _api_list_sources() -> Response:
        agg = require_aggregator(svc, what="sources listing")
        cards = await agg.list_sources()
        return JSONResponse({"sources": [serialize_source_card(c) for c in cards]})

    @app.get("/api/sources/azure/attachment/{attachment_id}")
    async def _azure_attachment(request: Request, attachment_id: str) -> Response:
        """Stream an Azure DevOps work-item attachment with the configured PAT.

        Embedded ``<img>`` tags in Azure descriptions get rewritten to this
        path at ingestion. We re-issue the request with auth so the browser
        can render images that would otherwise 401.
        """
        from notesmcp.sources.azure import AzureSource

        agg = require_aggregator(svc, what="azure attachment")
        require_source(agg, "azure")
        # Lightweight GUID validation — Azure attachment IDs are UUIDs.
        if not re.fullmatch(
            r"[a-fA-F0-9]{8}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{4}-[a-fA-F0-9]{12}",
            attachment_id,
        ):
            return JSONResponse(
                {"code": "invalid_attachment_id", "message": "expected a UUID"},
                status_code=400,
            )
        source = agg.get_source("azure")
        if not isinstance(source, AzureSource):
            return JSONResponse(
                {"code": "azure_unconfigured", "message": "azure source not configured"},
                status_code=503,
            )
        try:
            content, _content_type = await source.fetch_attachment(attachment_id)
        except Exception:
            logger.exception("azure_attachment_fetch_failed")
            return JSONResponse(
                {"code": "attachment_fetch_failed", "message": "upstream fetch failed"},
                status_code=502,
            )
        # Azure returns `application/octet-stream` for most downloads, which
        # browsers won't render in <img>. Sniff the well-known image magic
        # bytes so embedded screenshots render inline; fall back to whatever
        # Azure said. SVG is intentionally NOT sniffed — same-origin SVG with
        # inline <script> is an XSS vector for any user who can write a work
        # item description.
        resolved_type = _sniff_image_type(content) or "application/octet-stream"
        # Defense-in-depth headers. CSP `sandbox` neutralises any script that
        # somehow sneaks through (e.g. an SVG that bypasses sniffing because
        # Azure mislabeled it); X-Content-Type-Options stops the browser from
        # re-sniffing into something more permissive. `private` cache scope
        # because the bytes are tied to the configured PAT.
        return Response(
            body=content,
            content_type=resolved_type,
            headers={
                "Cache-Control": "private, max-age=3600",
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/sources/{name}/sync")
    async def _api_sync_source(name: str) -> Response:
        agg = require_aggregator(svc, what="source sync")
        require_source(agg, name)
        _spawn_bg(agg.sync_source(name))
        return Response(status_code=202)

    @app.post("/api/sources/sync-all")
    async def _api_sync_all() -> Response:
        agg = require_aggregator(svc, what="sync-all")
        _spawn_bg(agg.sync_all())
        return Response(status_code=202)

    @app.post("/webhooks/{source}")
    async def _webhook_receiver(request: Request, source: str) -> Response:
        """Receive a provider webhook, verify it, schedule a sync, fan out an SSE event."""
        # Reject oversize BEFORE any DB/config work. Reads the body once
        # (Veloce buffers it anyway) and short-circuits if too big. Closes
        # the "unconfigured source can still soak up MiBs of body" window
        # and returns a stable 413 with a `limit` field the tests + clients
        # rely on.
        body = await request.body()
        if len(body) > WEBHOOK_MAX_BODY_BYTES:
            return JSONResponse(
                {
                    "code": "webhook_too_large",
                    "message": f"body exceeds {WEBHOOK_MAX_BODY_BYTES} bytes",
                    "limit": WEBHOOK_MAX_BODY_BYTES,
                },
                status_code=413,
            )
        agg = require_aggregator(svc, what="webhooks")
        require_source(agg, source)
        if not agg.is_configured(source):
            return JSONResponse(
                {"code": "source_unconfigured", "message": f"source {source!r} unconfigured"},
                status_code=503,
            )
        # If the provider declares a webhook_secret field, require it at
        # receive time. An unset secret would otherwise leave the endpoint
        # unauthenticated since signature verification short-circuits.
        provider = agg.get_source(source)
        if provider is not None and any(
            f.key == "webhook_secret" for f in provider.CREDENTIAL_SCHEMA.fields
        ):
            secret = await agg.resolve_credential(source, "webhook_secret")
            if not secret:
                return JSONResponse(
                    {
                        "error": "webhook_secret_required",
                        "hint": (
                            f"configure NOTESMCP_{source.upper()}_WEBHOOK_SECRET to enable "
                            "webhook signature verification"
                        ),
                    },
                    status_code=503,
                )
        headers = {k: v for k, v in request.headers.items()}
        # Replay protection: if the provider stamps a delivery id (GitHub's
        # X-GitHub-Delivery, Todoist's X-Todoist-Delivery-Id, etc.),
        # de-dupe against a rolling in-memory window so a captured
        # request cannot be re-fired to burn rate-limit or force redundant
        # syncs. In-memory is fine for a single-process deploy; a multi-
        # worker deploy would need a shared store.
        delivery_id = (
            headers.get("x-github-delivery")
            or headers.get("x-todoist-delivery-id")
            or headers.get("x-notion-delivery-id")
        )
        if delivery_id:
            key = f"{source}:{delivery_id}"
            if key in _WEBHOOK_DELIVERY_SEEN:
                return JSONResponse(
                    {"code": "webhook_replay", "message": "delivery id already seen"},
                    status_code=200,  # ack so provider stops retrying
                )
            _WEBHOOK_DELIVERY_SEEN[key] = True
            # Approximate LRU trim: at cap, drop the OLDEST half. Dict is
            # insertion-ordered on py3.7+ so `list(...)` gives us that order
            # cheaply. Preserves the most-recent half against replay while
            # bounding memory.
            if len(_WEBHOOK_DELIVERY_SEEN) > _WEBHOOK_DELIVERY_CAP:
                to_drop = len(_WEBHOOK_DELIVERY_SEEN) - (_WEBHOOK_DELIVERY_CAP // 2)
                for old_key in list(_WEBHOOK_DELIVERY_SEEN)[:to_drop]:
                    _WEBHOOK_DELIVERY_SEEN.pop(old_key, None)
        result = await agg.handle_webhook_for(source, headers=headers, body=body)
        if not result["accepted"]:
            return JSONResponse(
                {"code": "webhook_rejected", "message": result["detail"]},
                status_code=400,
            )
        if result["triggered_sync"]:
            _spawn_bg(agg.sync_source(source))
            await agg.publish_event(
                {
                    "type": "source_webhook",
                    "source": source,
                    "changed": result["changed_item_ids"],
                }
            )
        return JSONResponse({"ok": True, "detail": result["detail"]})

    @app.get("/api/events")
    async def _api_events(request: Request) -> Response:
        """Server-Sent Events stream for dashboard push notifications."""
        agg = require_aggregator(svc, what="events")
        # Gate at the route boundary so an over-cap client sees a clean 503
        # rather than a 200 followed by a broken stream. The matching check
        # inside `subscribe_events` stays as defence-in-depth for non-HTTP
        # subscribers (MCP tools, tests).
        if agg.event_subscriber_count() >= MAX_SSE_SUBSCRIBERS:
            return JSONResponse(
                {
                    "code": "too_many_subscribers",
                    "message": "sse subscriber cap reached",
                    "max": MAX_SSE_SUBSCRIBERS,
                },
                status_code=503,
            )

        async def _stream() -> Any:
            # `request.is_disconnected()` is dead code in this Veloce build
            # (always returns False). Disconnect is detected by the ASGI
            # server raising on the next yield; the `async with` cleanup then
            # removes the subscriber.
            async with agg.subscribe_events() as queue:
                yield b"event: connected\ndata: {}\n\n"
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=SSE_HEARTBEAT_SECS)
                    except TimeoutError:
                        yield b": keepalive\n\n"
                    else:
                        event_type = str(event.get("type") or "message")
                        payload = json.dumps(event)
                        yield f"event: {event_type}\ndata: {payload}\n\n".encode()

        return StreamingResponse(
            _stream(),
            content_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
        )


__all__ = ["register"]
