"""Tags HTML catalog page — flat rank-leading table + bulk-tag drawer.

Server-render fetches every tag + counts per tag in one pass (single
find_items scan grouped by tag_id in Python) so the per-row count
column doesn't fan out to N calls. Client-side JS runs the bulk-tag
composer via the existing /api/bulk-tag endpoint.
"""

from __future__ import annotations

from collections import Counter
from statistics import median
from typing import Annotated

from veloce import APIRouter, Depends, Request, Response

from notesmcp.core.models import ItemQuery
from notesmcp.web.deps import WriteService, get_service

router = APIRouter(tags=["tags"])


_LIST_CAP = 200
_ITEM_SCAN_CAP = 5000


@router.get("/tags")
async def tags_page(
    request: Request,
    svc: Annotated[WriteService, Depends(get_service)],
    q: str | None = None,
) -> Response:
    """Tag catalog sorted by usage count desc."""
    tags = await svc.list_tags()
    # One find_items scan; group tag_ids in Python to avoid a per-tag
    # find_items call. include_archived so the tag counts reflect ALL
    # items the tag is attached to, not just the visible-by-default set.
    items = await svc.find_items(
        ItemQuery(limit=_ITEM_SCAN_CAP, include_snoozed=True, include_archived=True)
    )
    by_tag: Counter[str] = Counter()
    for it in items:
        for tid in it.tag_ids or ():
            by_tag[str(tid)] += 1

    q_norm = (q or "").strip().lower()
    filtered = [t for t in tags if not q_norm or q_norm in t.name.lower()]
    ranked = sorted(
        filtered,
        key=lambda t: (-by_tag.get(str(t.id), 0), t.name),
    )
    truncated = len(ranked) > _LIST_CAP
    window = ranked[:_LIST_CAP]

    counts = [by_tag.get(str(t.id), 0) for t in tags]
    zero_count = sum(1 for c in counts if c == 0)
    top_count = max(counts) if counts else 0
    median_count = round(median(counts), 1) if counts else 0

    rows = [
        {
            "id": str(t.id),
            "name": t.name,
            "count": by_tag.get(str(t.id), 0),
        }
        for t in window
    ]
    resp: Response = request.app.state.templates.TemplateResponse(
        "tags.html",
        {
            "view_title": "Tags",
            "rows": rows,
            "row_count": len(rows),
            "total": len(tags),
            "kpis": {
                "total": len(tags),
                "zero": zero_count,
                "top": top_count,
                "median": median_count,
                "truncated": truncated,
            },
            "truncated": truncated,
            "filter_q": q or "",
        },
    )
    return resp


__all__ = ["router"]
