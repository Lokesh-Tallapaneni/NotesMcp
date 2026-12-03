"""HTML pages, grouped by domain. Pages are shells; their data comes from ``web/api``."""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.web.pages import notes, projects, records, redirects, system, work

router = APIRouter()
for _module in (work, notes, projects, records, system, redirects):
    router.include_router(_module.router)

__all__ = ["router"]
