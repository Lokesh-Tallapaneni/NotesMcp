"""The Today page and closing the day."""

from __future__ import annotations

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.tasks import PlanResponse, TaskRowResponse


class PlannedTaskRowResponse(TaskRowResponse):
    plan: PlanResponse


class HoldingUpResponse(WireModel):
    """One task in the longest chain of tasks waiting on each other."""

    id: str
    title: str
    done: bool
    ref: str | None = None


class TodayWeekResponse(WireModel):
    done: int
    done_last_week: int
    done_unreviewed: int
    overdue: int
    open: int


class ProjectTallyResponse(WireModel):
    """Open, overdue, waiting and done task counts for one project name."""

    project: str
    # The project to open from the row; null for the "No project" row.
    project_id: str | None
    open: int
    overdue: int
    waiting: int
    done: int


class RecentEntryResponse(WireModel):
    kind: str
    item_id: str
    item_title: str
    at: str


class BackFromSnoozeResponse(WireModel):
    id: str
    title: str
    source: str
    done: bool


class PinnedNoteResponse(WireModel):
    id: str
    title: str
    updated_at: str


class TodayViewResponse(WireModel):
    """Everything the Today page renders."""

    date: str
    act_now: list[TaskRowResponse]
    overdue_total: int
    overdue_hidden: int
    planned: list[PlannedTaskRowResponse]
    planned_evening: list[PlannedTaskRowResponse]
    holding_up: list[HoldingUpResponse]
    rest_of_week: list[TaskRowResponse]
    week: TodayWeekResponse
    by_project: list[ProjectTallyResponse]
    created_per_day: dict[str, int]
    done_per_day: dict[str, int]
    recent: list[RecentEntryResponse]
    back_from_snooze: list[BackFromSnoozeResponse]
    pinned_notes: list[PinnedNoteResponse]


class DayEntryResponse(WireModel):
    id: str
    title: str
    due_at: str | None


class SlippedEntryResponse(DayEntryResponse):
    # True when the task was due (not just planned) on or before today.
    deadline: bool
    # Its plan before the day closes, which Undo of "move to tomorrow" puts back; null if none.
    plan: PlanResponse | None


class CloseTheDayResponse(WireModel):
    date: str
    done: list[DayEntryResponse]
    slipped: list[SlippedEntryResponse]
    slipped_total: int
    tomorrow: list[DayEntryResponse]
