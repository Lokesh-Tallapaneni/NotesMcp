"""Command-palette entries: jump to a page, project, tag or item, or run a command."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from urllib.parse import urlencode

from notesmcp.aggregator import AggregatorService
from notesmcp.core.models import Project
from notesmcp.services._shared import project_path

# Commands the palette can run: id, label, hint. The client knows how to perform each id.
COMMANDS: tuple[tuple[str, str, str], ...] = (
    ("new-item", "New item", "C"),
    ("sync-all", "Sync all sources now", "Admin"),
    ("shortcuts", "Show keyboard shortcuts", "?"),
    ("create-key", "Create an agent key", "Settings"),
)


def _paths(projects: Sequence[Project]) -> dict[str, str]:
    rows = {str(p.id): {"name": p.name, "parent_id": p.parent_id} for p in projects}
    return {pid: project_path(pid, rows) for pid in rows}


def _project_entry(project: Project, paths: dict[str, str]) -> dict[str, Any]:
    """A project by its path, opening its own page: sibling projects may share a name."""
    return {
        "kind": "project",
        "id": str(project.id),
        "label": paths[str(project.id)],
        "sub": "",
        "href": f"/projects/{project.id}",
    }


def _commands(fragment: str) -> list[dict[str, str]]:
    frag = fragment.strip().lower()
    return [
        {"kind": "command", "label": label, "sub": hint, "href": f"#cmd-{cid}", "action": cid}
        for cid, label, hint in COMMANDS
        if not frag or frag in label.lower()
    ]


_MAX_ENTRIES = 30


async def palette_entries(svc: AggregatorService, q: str) -> list[dict[str, str]]:
    """Entries for a palette query (``#tag``, ``project:x``, ``source:x``, ``>cmd``, ``@who``).

    Capped at _MAX_ENTRIES after de-duplicating by (kind, href), "See all results" always last;
    item and note entries carry the item id.
    """
    q = (q or "").strip()
    items: list[dict[str, str]] = []

    if q.startswith(">"):
        return _commands(q[1:])
    if q.startswith("@"):
        who = q[1:].strip()
        if not who:
            return []
        return [
            {
                "kind": "person",
                "label": f"Assigned to {who}",
                "sub": "",
                "href": "/search?" + urlencode({"q": f"assignee:{who}"}),
            }
        ]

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
        ("review", "Review", "/review"),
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
        projects = await svc.list_projects()
        paths = _paths(projects)
        for p in projects:
            if not frag or frag in p.name.lower():
                items.append(_project_entry(p, paths))
    # Source lookup
    elif q.lower().startswith("source:"):
        frag = q.split(":", 1)[1].strip().lower()
        for s in await svc.list_sources(with_counts=False):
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
            projects = await svc.list_projects()
            paths = _paths(projects)
            for p in projects:
                if ql in p.name.lower():
                    items.append(_project_entry(p, paths))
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
    # The palette is for jumping and acting; browsing every match is the Search page's job, so
    # its link is the last entry whatever comes before it (kept out of the de-dupe and the cap).
    more = (
        [
            {
                "kind": "run",
                "group": "more",
                "label": f"See all results for “{q}”",
                "sub": "Search page",
                "href": "/search?" + urlencode({"q": q}),
            }
        ]
        if q
        else []
    )
    room = _MAX_ENTRIES - len(more)
    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, str]] = []
    for entry in items:
        key = (entry["kind"], entry["href"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(entry)
        if len(deduped) >= room:
            break
    return deduped + more
