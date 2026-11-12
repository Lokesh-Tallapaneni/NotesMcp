"""Command-palette feed (⌘K): jump to a page, project, tag or item."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlencode

from veloce import APIRouter, Depends, JSONResponse, Response

from notesmcp.aggregator import AggregatorService
from notesmcp.web.deps import WriteService, get_service

router = APIRouter(prefix="/palette", tags=["palette"])

# Commands the palette can run: id, label, hint. The client knows how to perform each id.
COMMANDS: tuple[tuple[str, str, str], ...] = (
    ("new-item", "New item", "C"),
    ("sync-all", "Sync all sources now", "Admin"),
    ("shortcuts", "Show keyboard shortcuts", "?"),
    ("create-key", "Create an agent key", "Settings"),
)


def _commands(fragment: str) -> list[dict[str, str]]:
    frag = fragment.strip().lower()
    return [
        {"kind": "command", "label": label, "sub": hint, "href": f"#cmd-{cid}", "action": cid}
        for cid, label, hint in COMMANDS
        if not frag or frag in label.lower()
    ]


@router.get("")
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
    Returns {items: [{kind, label, sub, href, id?}, ...]} capped at ~30; `item` (task) and
    `note` entries carry the item id so the client can preview them.
    """
    q = (q or "").strip()
    items: list[dict[str, str]] = []

    if q.startswith(">"):
        return JSONResponse({"items": _commands(q[1:])})
    if q.startswith("@"):
        who = q[1:].strip()
        if not who:
            return JSONResponse({"items": []})
        return JSONResponse(
            {
                "items": [
                    {
                        "kind": "person",
                        "label": f"Assigned to {who}",
                        "sub": "",
                        "href": "/search?" + urlencode({"q": f"assignee:{who}"}),
                    }
                ]
            }
        )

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
                "label": f"Search: {q}",
                "sub": f"scope={scope}",
                "href": "/search?" + urlencode({"q": q}),
            }
        )

    # Scope shortcuts always available first
    scopes = [
        ("today", "Today", "/today"),
        ("inbox", "Inbox", "/inbox"),
        ("tasks", "Tasks", "/tasks"),
        ("upcoming", "Upcoming", "/upcoming"),
        ("notes", "Notes", "/notes"),
        ("projects", "Projects", "/projects"),
        ("tags", "Tags", "/tags"),
        ("tree", "Tree", "/tree"),
        ("map", "Map", "/map"),
        ("insights", "Insights", "/insights"),
        ("activity", "Activity", "/activity"),
        ("agents", "Agents", "/agents"),
        ("sources", "Sources", "/sources"),
        ("archive", "Archive", "/archive"),
        ("welcome", "Get started", "/welcome"),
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
                    {
                        "kind": "tag",
                        "label": "#" + t.name,
                        "sub": "",
                        "href": "/search?" + urlencode({"q": "#" + t.name}),
                    }
                )
    # Project lookup — `project:foo` or bare match against project name
    elif q.lower().startswith("project:"):
        frag = q.split(":", 1)[1].strip().lower()
        for p in await svc.list_projects():
            if not frag or frag in p.name.lower():
                items.append(
                    {
                        "kind": "project",
                        "label": p.name,
                        "sub": "",
                        "href": "/search?" + urlencode({"q": "project:" + p.name}),
                    }
                )
    # Source lookup
    elif q.lower().startswith("source:") and isinstance(svc, AggregatorService):
        frag = q.split(":", 1)[1].strip().lower()
        for s in await svc.list_sources():
            if s.unconfigured:
                continue
            if not frag or frag in s.name.lower():
                items.append(
                    {
                        "kind": "source",
                        "label": s.name,
                        "sub": "",
                        "href": "/search?" + urlencode({"q": "source:" + s.name}),
                    }
                )
    else:
        # Bare text — items by title
        if q:
            for it in list(await svc.search(q, limit=15))[:15]:
                items.append(
                    {
                        "kind": "item" if it.is_task else "note",
                        "id": str(it.id),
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
                            "href": "/search?" + urlencode({"q": "project:" + p.name}),
                        }
                    )
            for t in await svc.list_tags():
                if ql in t.name.lower():
                    items.append(
                        {
                            "kind": "tag",
                            "label": "#" + t.name,
                            "sub": "",
                            "href": "/search?" + urlencode({"q": "#" + t.name}),
                        }
                    )

    items.extend(_commands(q))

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


__all__ = ["router"]
