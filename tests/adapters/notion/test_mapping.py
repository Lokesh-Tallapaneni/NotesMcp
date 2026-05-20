"""Tests for Notion JSON <-> cache-row mapping."""

from __future__ import annotations

from datetime import UTC, datetime

from notesmcp.adapters.notion._mapping import (
    item_to_properties,
    page_cache_id,
    page_project_name,
    page_tag_names,
    page_to_cache_row,
    project_cache_id,
    tag_cache_id,
)
from notesmcp.core.ids import ItemId, ProjectId, TagId
from notesmcp.core.models import Item


def _make_item(
    *,
    title: str = "Task",
    body: str = "",
    done: bool = False,
    due_at: datetime | None = None,
    project_id: ProjectId | None = None,
) -> Item:
    now = datetime(2026, 5, 20, 10, 0, tzinfo=UTC)
    return Item(
        id=ItemId("i1"),
        title=title,
        body=body,
        is_task=True,
        done=done,
        done_at=now if done else None,
        due_at=due_at,
        snoozed_until=None,
        project_id=project_id,
        tag_ids=frozenset({TagId("t1")}),
        created_at=now,
        updated_at=now,
        archived=False,
    )


def _make_page(
    *,
    nt_id: str = "abc-123",
    title: str = "My task",
    body: str = "",
    done: bool = False,
    due_start: str | None = None,
    project_name: str | None = None,
    tag_names: list[str] | None = None,
    archived: bool = False,
    created_time: str = "2026-05-20T10:00:00.000Z",
    last_edited_time: str = "2026-05-20T11:00:00.000Z",
    title_prop: str = "Name",
) -> dict:  # type: ignore[type-arg]
    props: dict = {  # type: ignore[type-arg]
        title_prop: {"title": [{"plain_text": title, "text": {"content": title}}]},
        "Body": {"rich_text": [{"plain_text": body, "text": {"content": body}}] if body else []},
        "Done": {"checkbox": done},
        "Tags": {"multi_select": [{"name": n} for n in (tag_names or [])]},
        "Project": {"select": {"name": project_name} if project_name else None},
        "Due": {"date": {"start": due_start} if due_start else None},
    }
    return {
        "id": nt_id,
        "archived": archived,
        "created_time": created_time,
        "last_edited_time": last_edited_time,
        "properties": props,
    }


def test_cache_id_helpers() -> None:
    assert page_cache_id("abc") == "nt-page-abc"
    assert project_cache_id("Work") == "nt-project-Work"
    assert tag_cache_id("urgent") == "nt-tag-urgent"


def test_plain_text_concatenates_runs() -> None:
    page = _make_page(title_prop="Name")
    # Override the Body with two runs
    page["properties"]["Body"] = {
        "rich_text": [
            {"plain_text": "Hello ", "text": {"content": "Hello "}},
            {"plain_text": "world", "text": {"content": "world"}},
        ]
    }
    row = page_to_cache_row(page, title_prop="Name")
    assert row["body"] == "Hello world"


def test_plain_text_absent_returns_empty() -> None:
    page = _make_page(title_prop="Name")
    page["properties"]["Body"] = {"rich_text": []}
    row = page_to_cache_row(page, title_prop="Name")
    assert row["body"] == ""


def test_page_to_cache_row_open() -> None:
    page = _make_page(done=False, title_prop="Name")
    row = page_to_cache_row(page, title_prop="Name")
    assert row["done"] == 0
    assert row["done_at"] is None
    assert row["id"] == "nt-page-abc-123"
    assert row["nt_id"] == "abc-123"
    assert row["archived"] == 0


def test_page_to_cache_row_done() -> None:
    page = _make_page(done=True, last_edited_time="2026-05-20T11:00:00.000Z", title_prop="Name")
    row = page_to_cache_row(page, title_prop="Name")
    assert row["done"] == 1
    assert row["done_at"] == "2026-05-20T11:00:00.000Z"


def test_page_to_cache_row_with_due() -> None:
    page = _make_page(due_start="2026-06-01", title_prop="Name")
    row = page_to_cache_row(page, title_prop="Name")
    assert row["due_at"] == "2026-06-01"


def test_page_to_cache_row_archived() -> None:
    page = _make_page(archived=True, title_prop="Name")
    row = page_to_cache_row(page, title_prop="Name")
    assert row["archived"] == 1


def test_page_project_name() -> None:
    page_with = _make_page(project_name="Work", title_prop="Name")
    assert page_project_name(page_with) == "Work"

    page_without = _make_page(title_prop="Name")
    assert page_project_name(page_without) is None


def test_page_tag_names() -> None:
    page = _make_page(tag_names=["bug", "urgent"], title_prop="Name")
    assert page_tag_names(page) == ["bug", "urgent"]

    page_empty = _make_page(title_prop="Name")
    assert page_tag_names(page_empty) == []


def test_item_to_properties_minimal() -> None:
    item = _make_item()
    props = item_to_properties(item, title_prop="Name", project_name=None, tag_names=[])
    assert props["Name"]["title"] == [{"type": "text", "text": {"content": "Task"}}]
    assert props["Tags"]["multi_select"] == []
    assert props["Project"]["select"] is None
    assert props["Due"]["date"] is None
    assert props["Done"]["checkbox"] is False


def test_item_to_properties_full() -> None:
    due = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    item = _make_item(title="Ship it", body="desc", done=True, due_at=due)
    props = item_to_properties(
        item, title_prop="Name", project_name="Work", tag_names=["bug", "p1"]
    )
    assert props["Name"]["title"][0]["text"]["content"] == "Ship it"
    assert props["Body"]["rich_text"][0]["text"]["content"] == "desc"
    assert props["Done"]["checkbox"] is True
    assert props["Project"]["select"] == {"name": "Work"}
    assert props["Tags"]["multi_select"] == [{"name": "bug"}, {"name": "p1"}]
    assert props["Due"]["date"] == {"start": "2026-06-01"}
