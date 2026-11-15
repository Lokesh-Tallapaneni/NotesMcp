"""ParsedQuery.to_filters, ItemQuery.merge and the storage-side SQL for them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.cache._types import search_filters_sql
from notesmcp.core.clock import LocalDay, load_zone
from notesmcp.core.models import ItemQuery
from notesmcp.core.search_query import parse_search_query

NOW = datetime(2026, 11, 12, 15, 30, tzinfo=UTC)
MIDNIGHT = NOW.replace(hour=0, minute=0)
DAY = LocalDay(clock=lambda: NOW)


def _f(text: str) -> ItemQuery:
    return parse_search_query(text).to_filters(DAY)


def test_a_plain_query_has_no_filters() -> None:
    assert _f("just words") == ItemQuery()


def test_open_and_done_flags_set_done() -> None:
    assert _f("is:open").done is False and _f("is:done").done is True


def test_task_and_note_flags_set_is_task() -> None:
    assert _f("is:task").is_task is True and _f("is:note").is_task is False


def test_tags_project_and_doing_become_tag_and_project_constraints() -> None:
    f = _f("#q4 project:Checkout is:doing")
    assert f.tags == ("q4", "doing") and f.project_name == "Checkout"


def test_assignee_me_is_assigned_to_me_and_a_name_is_an_assignee() -> None:
    assert _f("assignee:me").assigned_to_me is True and _f("assignee:me").assignee is None
    named = _f("assignee:Priya")
    assert named.assignee == "Priya" and named.assigned_to_me is None


def test_due_today_spans_the_local_day_and_week_spans_seven_days() -> None:
    today, week = _f("due:today"), _f("due:week")
    assert (today.due_from, today.due_until) == (MIDNIGHT, MIDNIGHT + timedelta(days=1))
    assert week.due_until == MIDNIGHT + timedelta(days=7)


@pytest.mark.parametrize(
    ("now", "local_midnight"),
    [
        # 01:30 on the 13th in India: today is already the 13th there.
        (datetime(2026, 11, 12, 20, 0, tzinfo=UTC), datetime(2026, 11, 12, 18, 30, tzinfo=UTC)),
        # 22:30 on the 12th in India: still the 12th.
        (datetime(2026, 11, 12, 17, 0, tzinfo=UTC), datetime(2026, 11, 11, 18, 30, tzinfo=UTC)),
    ],
)
def test_due_today_and_week_follow_the_configured_zone(
    now: datetime, local_midnight: datetime
) -> None:
    day = LocalDay(zone=load_zone("Asia/Kolkata"), clock=lambda: now)
    today = parse_search_query("due:today").to_filters(day)
    week = parse_search_query("due:week").to_filters(day)
    assert (today.due_from, today.due_until) == (local_midnight, local_midnight + timedelta(days=1))
    assert week.due_until == local_midnight + timedelta(days=7)


def test_overdue_means_the_due_day_has_passed_not_just_the_due_time() -> None:
    assert _f("due:overdue").overdue_before == MIDNIGHT == _f("is:overdue").overdue_before
    assert _f("due:today").overdue_before is None


def test_no_due_and_snoozed_are_relative_to_now() -> None:
    assert _f("due:none").no_due is True
    assert _f("is:snoozed").snoozed_after == NOW


def test_stale_means_open_tasks_untouched_for_the_given_days() -> None:
    f = parse_search_query("is:stale").to_filters(DAY, stale_days=30)
    assert f.is_task is True and f.done is False
    assert f.updated_before == NOW - timedelta(days=30)


def test_type_and_state_pass_through() -> None:
    f = _f("type:Bug state:Active")
    assert (f.item_type, f.state) == ("Bug", "Active")


def test_merge_ors_booleans_dedups_tags_and_lets_the_other_side_win() -> None:
    a = ItemQuery(tags=("x", "y"), blocked=True, done=False, state="A")
    b = ItemQuery(tags=("y", "z"), done=True)
    m = a.merge(b)
    assert m.tags == ("x", "y", "z") and m.blocked is True
    assert m.done is True and m.state == "A"
    assert a.merge(None) is a


def test_no_filters_produce_no_sql() -> None:
    assert search_filters_sql(ItemQuery()) == ([], [])


@pytest.mark.parametrize(
    ("filters", "fragment", "param"),
    [
        (ItemQuery(done=True), "done = ?", 1),
        (ItemQuery(is_task=False), "is_task = ?", 0),
        (ItemQuery(no_due=True), "due_at IS NULL", None),
        (ItemQuery(updated_before=NOW), "updated_at < ?", NOW.isoformat()),
        (ItemQuery(item_type="Bug"), "work_item_type", "bug"),
    ],
)
def test_each_filter_becomes_a_parameterised_clause(
    filters: ItemQuery, fragment: str, param: object
) -> None:
    clauses, params = search_filters_sql(filters)
    assert len(clauses) == 1 and fragment in clauses[0]
    assert params == ([] if param is None else [param])


def test_a_prefix_qualifies_every_column_and_text_never_enters_the_sql() -> None:
    hostile = "x'; DROP TABLE items; --"
    clauses, params = search_filters_sql(ItemQuery(done=False, project_name=hostile), "items.")
    assert clauses[0].startswith("items.done") and "items.project_id" in clauses[1]
    assert hostile not in " ".join(clauses) and params == [0, hostile]
