"""v3 pages (Today, Tasks) and the JSON endpoints that fill them.

The pages are static shells; every number and row comes from ``/api/*`` so a refresh only
re-fetches data and the browser never reloads the page to see changes.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from veloce import APIRouter, Depends, Request, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.core.ids import as_item_id
from notesmcp.security import api_keys as ak
from notesmcp.web import state as app_state
from notesmcp.web import task_views
from notesmcp.web.deps import WriteService, get_aggregator, get_service

router = APIRouter(tags=["v3"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]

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
    """Changes whenever a v3 asset changes, so the 1 h static cache never serves a stale one."""
    return str(int(max((_STATIC / name).stat().st_mtime for name in _ASSETS)))


def _page(request: Request, template: str, title: str, nav: str, **extra: Any) -> Response:
    resp: Response = app_state.templates(request).TemplateResponse(
        template,
        {"request": request, "view_title": title, "nav": nav, "asset_v": _asset_version(), **extra},
    )
    return resp


@router.get("/today")
async def today_page(request: Request) -> Response:
    return _page(request, "today.html", "Today", "today")


@router.get("/tasks")
async def tasks_page(request: Request) -> Response:
    return _page(request, "tasks.html", "Tasks", "tasks")


@router.get("/notes")
async def notes_page(request: Request) -> Response:
    return _page(request, "notespage.html", "Notes", "notes")


@router.get("/upcoming")
async def upcoming_page(request: Request) -> Response:
    return _page(request, "upcomingpage.html", "Upcoming", "upcoming")


@router.get("/archive")
async def archive_page(request: Request) -> Response:
    return _page(request, "listpage.html", "Archive", "archive")


@router.get("/insights")
async def insights_page(request: Request) -> Response:
    return _page(request, "insights.html", "Insights", "insights")


@router.get("/projects")
async def projects_page(request: Request) -> Response:
    return _page(request, "adminpage.html", "Projects", "projects")


@router.get("/projects/{project_id}")
async def project_page(request: Request, project_id: str) -> Response:
    return _page(request, "projectpage.html", "Project", "projects", project_id=project_id)


@router.get("/tags")
async def tags_page(request: Request) -> Response:
    return _page(request, "adminpage.html", "Tags", "tags")


@router.get("/activity")
async def activity_page(request: Request) -> Response:
    return _page(request, "adminpage.html", "Activity", "activity")


@router.get("/sources")
async def sources_page(request: Request) -> Response:
    return _page(request, "adminpage.html", "Sources", "sources")


@router.get("/tree")
async def tree_page(request: Request) -> Response:
    return _page(request, "graphpage.html", "Tree", "tree")


@router.get("/map")
async def map_page(request: Request) -> Response:
    return _page(request, "graphpage.html", "Map", "map")


@router.get("/api/graph-view")
async def api_graph_view(agg: _Agg) -> dict[str, Any]:
    """Items, parents and dependency edges for the Tree and Map pages."""
    return await task_views.graph_view(agg)


@router.get("/item/{item_id}")
async def item_page(
    request: Request, item_id: str, svc: Annotated[WriteService, Depends(get_service)]
) -> Response:
    await svc.get_item(as_item_id(item_id))  # 404 for an unknown item
    return _page(request, "itempage.html", "Item", "tasks", item_id=item_id)


@router.get("/api/items/{item_id}/view")
async def api_item_view(
    item_id: str, svc: Annotated[WriteService, Depends(get_service)]
) -> dict[str, Any]:
    """Item, rendered Markdown body, relationships, links and last change in one call."""
    return await task_views.item_view(svc, item_id)


@router.get("/search")
async def search_page(request: Request, q: str = "") -> Response:
    return _page(request, "miscpage.html", "Search", "search", q=q)


@router.get("/inbox")
async def inbox_page(request: Request) -> Response:
    return _page(request, "miscpage.html", "Inbox", "inbox")


@router.get("/welcome")
async def welcome_page(request: Request) -> Response:
    return _page(request, "miscpage.html", "Welcome", "welcome")


@router.get("/agents")
async def agents_page(request: Request) -> Response:
    return _page(request, "miscpage.html", "Agents", "agents")


@router.get("/api/connected-keys")
async def api_connected_keys(agg: _Agg) -> dict[str, Any]:
    """Active API keys with their scope, last use and last change (who is connected)."""
    changes = await agg.cache.last_change_by_actor()
    now = datetime.now(UTC)
    today = await agg.cache.changes_by_actor_since(
        now.replace(hour=0, minute=0, second=0, microsecond=0)
    )
    week = await agg.cache.changes_by_actor_since(now - timedelta(days=7))
    keys = [
        {
            "changes_today": today.get(k.prefix, 0),
            "changes_week": week.get(k.prefix, 0),
            "label": k.label,
            "prefix": k.prefix,
            "scope": k.scope,
            "last_used_at": k.last_used_at,
            "expires_at": k.expires_at,
            "last_change": changes.get(k.prefix),
        }
        for k in await ak.list_keys(agg.cache)
        if k.revoked_at is None and not k.is_expired
    ]
    return {
        "keys": keys,
        "toolset": agg.settings.mcp_toolset,
        "changes_week": sum(week.get(str(k["prefix"]), 0) for k in keys),
        "pending_review": await agg.cache.count_unreviewed_changes(),
    }


@router.get("/api/nav-counts")
async def api_nav_counts(agg: _Agg) -> dict[str, Any]:
    """Sidebar badges and the per-source status list."""
    return await task_views.nav_counts(agg)


@router.get("/api/tasks-view")
async def api_tasks_view(agg: _Agg, include_done: bool = False) -> dict[str, Any]:
    """Every open task with status, project, dependency counts and tags."""
    return await task_views.tasks_view(agg, include_done=include_done)


@router.get("/api/project-view/{project_id}")
async def api_project_view(agg: _Agg, project_id: str) -> dict[str, Any]:
    """One project's counts, blockers, next due items, open tasks and notes."""
    return await task_views.project_view(agg, project_id)


@router.get("/api/sync-rules")
async def api_sync_rules(agg: _Agg) -> dict[str, Any]:
    """How syncing is configured (read-only; changed with NOTESMCP_* settings)."""
    settings = agg.settings
    return {
        "interval_secs": settings.background_sync_interval_secs,
        "background_sync": settings.stdio_background_sync,
        "archive_retention_days": settings.archive_retention_days,
        "env_var": "NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS",
    }


@router.get("/api/today-view")
async def api_today_view(agg: _Agg) -> dict[str, Any]:
    """Everything the Today page renders."""
    return await task_views.today_view(agg)


__all__ = ["router"]
