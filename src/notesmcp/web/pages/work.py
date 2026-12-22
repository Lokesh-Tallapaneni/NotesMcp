"""Daily-work pages: Today, Tasks, Upcoming, Inbox, Welcome."""

from __future__ import annotations

from veloce import APIRouter, Request, Response

from notesmcp.web.pages._render import render_page

router = APIRouter(tags=["pages"])


@router.get("/today")
async def today_page(request: Request) -> Response:
    return render_page(request, "today.html", "Today", "today")


@router.get("/tasks")
async def tasks_page(request: Request) -> Response:
    return render_page(request, "tasks.html", "Tasks", "tasks")


@router.get("/upcoming")
async def upcoming_page(request: Request) -> Response:
    return render_page(request, "upcomingpage.html", "Upcoming", "upcoming")


@router.get("/inbox")
async def inbox_page(request: Request) -> Response:
    return render_page(request, "inboxpage.html", "Inbox", "inbox")


@router.get("/review")
async def review_page(request: Request) -> Response:
    return render_page(request, "inboxpage.html", "Review", "review")


@router.get("/welcome")
async def welcome_page(request: Request) -> Response:
    return render_page(request, "connectpage.html", "Welcome", "welcome", kind="welcome")


__all__ = ["router"]
