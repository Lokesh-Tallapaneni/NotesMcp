"""Command-palette entries: jump to a page, project, tag or item, or run a command."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NotRequired, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.models import Project
from notesmcp.core.paths import PAGES, item_page_url, project_page_url, search_page_url
from notesmcp.services._shared import project_path


class PaletteEntry(TypedDict):
    """One line of the command palette; ``id`` for an item, ``action`` for a command."""

    kind: str
    label: str
    sub: str
    href: str
    id: NotRequired[str]
    action: NotRequired[str]
    group: NotRequired[str]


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


def _project_entry(project: Project, paths: dict[str, str]) -> PaletteEntry:
    """A project by its path, opening its own page: sibling projects may share a name."""
    return {
        "kind": "project",
        "id": str(project.id),
        "label": paths[str(project.id)],
        "sub": "",
        "href": project_page_url(str(project.id)),
    }


def _commands(fragment: str) -> list[PaletteEntry]:
    frag = fragment.strip().lower()
    return [
        {"kind": "command", "label": label, "sub": hint, "href": f"#cmd-{cid}", "action": cid}
        for cid, label, hint in COMMANDS
        if not frag or frag in label.lower()
    ]


_MAX_ENTRIES = 30


async def palette_entries(svc: AggregatorService, q: str) -> list[PaletteEntry]:
    """Entries for a palette query (``#tag``, ``project:x``, ``source:x``, ``>cmd``, ``@who``).

    Capped at _MAX_ENTRIES after de-duplicating by (kind, href); one entry opens the Search page;
    item and note entries carry the item id.
    """
    q = (q or "").strip()
    items: list[PaletteEntry] = []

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
                "href": search_page_url(f"assignee:{who}"),
            }
        ]

    # A filter query (`due:today`, `is:snoozed`, ...) is meant for the Search page: offer it first.
    syntax_kws = ("due:", "done:", "is:", "updated:", "assigned:")
    if any(tok in q.lower() for tok in syntax_kws):
        items.append(
            {
                "kind": "run",
                "label": f"Search: {q}",
                "sub": "Search page",
                "href": search_page_url(q),
            }
        )

    # Pages come up as you type; with an empty box the sidebar already lists them all.
    ql = q.lower()
    for page in PAGES:
        if q and ql in page.label.lower():
            items.append({"kind": "scope", "label": page.label, "sub": "", "href": page.href})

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
                        "href": search_page_url("#" + t.name),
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
                        "href": search_page_url("source:" + s.name),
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
                        "href": item_page_url(str(it.id)),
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
                            "href": search_page_url("#" + t.name),
                        }
                    )

    items.extend(_commands(q))
    # The palette is for jumping and acting; browsing every match is the Search page's job, so
    # its link is the last entry whatever comes before it (kept out of the cap), unless a filter
    # query already offers that same search first.
    search_href = search_page_url(q)
    more: list[PaletteEntry] = (
        [
            {
                "kind": "run",
                "group": "more",
                "label": f"See all results for “{q}”",
                "sub": "Search page",
                "href": search_href,
            }
        ]
        if q and not any(entry["href"] == search_href for entry in items)
        else []
    )
    room = _MAX_ENTRIES - len(more)
    seen: set[tuple[str, str]] = set()
    deduped: list[PaletteEntry] = []
    for entry in items:
        key = (entry["kind"], entry["href"])
        if key in seen:
            continue
        seen.add(key)
        deduped.append(entry)
        if len(deduped) >= room:
            break
    return deduped + more
