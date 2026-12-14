"""Remote write-through tests for TodoistSource."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs

import httpx
import pytest
import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError, NotFoundError, ValidationError
from notesmcp.sources.todoist.source import TodoistSource
from tests.databases import make_cache
from tests.providers._context import source_context


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


def _make_source(cache: UnifiedCache) -> TodoistSource:
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    settings.todoist_user_id = "user-uuid-1"
    settings.timezone = "Europe/Berlin"
    return TodoistSource(source_context(cache, "todoist", settings))


def _ok_probe(mock: respx.MockRouter) -> None:
    mock.post("/api/v1/sync").mock(return_value=Response(200, json={"items": []}))


@pytest.mark.asyncio
async def test_mark_done_posts_close(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/task-42/close").mock(return_value=Response(204))
        await src.mark_done(external_id="task-42", external_url=None)
    assert route.called


@pytest.mark.asyncio
async def test_mark_undone_posts_reopen(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/task-42/reopen").mock(return_value=Response(204))
        await src.mark_undone(external_id="task-42", external_url=None)
    assert route.called


@pytest.mark.asyncio
async def test_set_due_posts_due_datetime(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    when = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/task-42").mock(
            return_value=Response(200, json={"id": "task-42", "due": None})
        )
        route = mock.post("/api/v1/tasks/task-42").mock(return_value=Response(200, json={}))
        await src.set_due(external_id="task-42", external_url=None, due_at=when)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["due_datetime"].startswith("2026-07-01")


@pytest.mark.asyncio
async def test_set_due_clear_uses_null_not_nl(cache: UnifiedCache) -> None:
    """Clearing a due date uses Todoist's documented null-clear semantics.

    Regression: the previous implementation passed `due_string="no date"`,
    which relies on Todoist's NLP. The documented path is explicit nulls.
    """
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        route = mock.post("/api/v1/tasks/task-42").mock(return_value=Response(200, json={}))
        await src.set_due(external_id="task-42", external_url=None, due_at=None)
    body = json.loads(route.calls.last.request.content.decode())
    assert body["due_date"] is None
    assert body["due_datetime"] is None
    assert body["due_string"] is None
    assert "no date" not in (body.get("due_string") or "")


@pytest.mark.asyncio
async def test_http_400_raises_adapter_error(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.post("/api/v1/tasks/task-42/close").mock(return_value=Response(400))
        with pytest.raises(AdapterError) as ei:
            await src.mark_done(external_id="task-42", external_url=None)
    assert ei.value.backend == "todoist"


_RECURRING_DUE = {
    "date": "2026-06-29",
    "string": "every monday",
    "lang": "en",
    "is_recurring": True,
    "timezone": None,
}


def _answer_commands(status: object):  # type: ignore[no-untyped-def]
    """A sync endpoint that reports ``status`` for every command it receives."""

    def answer(request: httpx.Request) -> Response:
        form = parse_qs(request.content.decode())
        if "commands" not in form:
            return Response(200, json={"items": []})
        commands = json.loads(form["commands"][0])
        return Response(200, json={"sync_status": {c["uuid"]: status for c in commands}})

    return answer


async def _set_recurring_due(
    cache: UnifiedCache,
    status: object,
    due: dict[str, object] = _RECURRING_DUE,
    when: datetime = datetime(2026, 7, 6, 9, 0, tzinfo=UTC),
) -> respx.Route:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        route = mock.post("/api/v1/sync").mock(side_effect=_answer_commands(status))
        mock.get("/api/v1/tasks/task-42").mock(
            return_value=Response(200, json={"id": "task-42", "due": due})
        )
        rest = mock.post("/api/v1/tasks/task-42").mock(return_value=Response(200, json={}))
        await src.set_due(external_id="task-42", external_url=None, due_at=when)
    assert not rest.called
    return route


@pytest.mark.asyncio
async def test_set_due_on_a_recurring_task_keeps_its_recurrence(cache: UnifiedCache) -> None:
    route = await _set_recurring_due(cache, "ok")
    form = parse_qs(route.calls.last.request.content.decode())
    (command,) = json.loads(form["commands"][0])
    assert command["type"] == "item_update"
    assert command["args"] == {
        "id": "task-42",
        "due": {"date": "2026-07-06T11:00:00", "string": "every monday", "lang": "en"},
    }


def _sent_date(route: respx.Route) -> str:
    form = parse_qs(route.calls.last.request.content.decode())
    (command,) = json.loads(form["commands"][0])
    return str(command["args"]["due"]["date"])


@pytest.mark.parametrize(
    ("zone", "when", "sent"),
    [
        (None, datetime(2026, 7, 5, 22, 0, tzinfo=UTC), "2026-07-06"),
        ("Europe/Berlin", datetime(2026, 7, 5, 22, 0, tzinfo=UTC), "2026-07-06"),
        (None, datetime(2026, 7, 6, 7, 0, tzinfo=UTC), "2026-07-06T09:00:00"),
        ("Asia/Tokyo", datetime(2026, 7, 6, 7, 0, tzinfo=UTC), "2026-07-06T07:00:00Z"),
    ],
)
async def test_a_recurring_due_keeps_its_kind(
    cache: UnifiedCache, zone: str | None, when: datetime, sent: str
) -> None:
    route = await _set_recurring_due(cache, "ok", {**_RECURRING_DUE, "timezone": zone}, when)
    assert _sent_date(route) == sent


async def test_a_day_due_is_sent_as_a_date_not_midnight(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    berlin_midnight = datetime(2026, 7, 5, 22, 0, tzinfo=UTC)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/task-42").mock(
            return_value=Response(200, json={"id": "task-42", "due": None})
        )
        route = mock.post("/api/v1/tasks/task-42").mock(return_value=Response(200, json={}))
        await src.set_due(external_id="task-42", external_url=None, due_at=berlin_midnight)
    assert json.loads(route.calls.last.request.content.decode()) == {"due_date": "2026-07-06"}


@pytest.mark.asyncio
async def test_set_due_on_a_recurring_task_fails_when_the_command_fails(
    cache: UnifiedCache,
) -> None:
    with pytest.raises(AdapterError, match="item_update failed"):
        await _set_recurring_due(cache, {"error": "Invalid date", "error_code": 20})


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (22, NotFoundError),
        (25, NotFoundError),
        (8, ValidationError),
        (15, ValidationError),
        (28, ValidationError),
    ],
)
@pytest.mark.asyncio
async def test_a_command_error_code_maps_to_the_project_error(
    cache: UnifiedCache, code: int, error: type[Exception]
) -> None:
    with pytest.raises(error, match="Upstream says no"):
        await _set_recurring_due(cache, {"error": "Upstream says no", "error_code": code})


@pytest.mark.asyncio
async def test_set_due_on_a_missing_task_is_not_found(cache: UnifiedCache) -> None:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/task-42").mock(return_value=Response(404, json={}))
        with pytest.raises(NotFoundError):
            await src.set_due(
                external_id="task-42", external_url=None, due_at=datetime(2026, 7, 6, tzinfo=UTC)
            )


@pytest.mark.parametrize(("responsible", "assigned"), [("user-uuid-1", 1), ("someone-else", 0)])
@pytest.mark.asyncio
async def test_import_remote_marks_assigned_to_me_from_the_identity(
    cache: UnifiedCache, responsible: str, assigned: int
) -> None:
    src = _make_source(cache)
    task = {"id": "task-77", "content": "Imported", "responsible_uid": responsible}
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        _ok_probe(mock)
        mock.get("/api/v1/tasks/task-77").mock(return_value=Response(200, json=task))
        item_id = await src.import_remote("task-77")
    row = await cache.get_item_row(item_id)
    assert row is not None
    assert row["assigned_to_me"] == assigned


async def _repeat(
    cache: UnifiedCache, phrase: str | None, due: dict[str, object] | None
) -> list[object]:
    src = _make_source(cache)
    with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
        route = mock.post("/api/v1/sync").mock(side_effect=_answer_commands("ok"))
        mock.get("/api/v1/tasks/task-42").mock(
            return_value=Response(200, json={"id": "task-42", "due": due})
        )
        await src.set_repeat(external_id="task-42", external_url=None, phrase=phrase)
    sent = []
    for call in route.calls:
        form = parse_qs(call.request.content.decode())
        if "commands" in form:
            sent += json.loads(form["commands"][0])
    return sent


@pytest.mark.asyncio
async def test_set_repeat_sends_the_phrase_as_the_due_string(cache: UnifiedCache) -> None:
    (command,) = await _repeat(cache, "every 2 weeks", None)  # type: ignore[misc]
    assert command["type"] == "item_update"  # type: ignore[index]
    assert command["args"] == {"id": "task-42", "due": {"string": "every 2 weeks"}}  # type: ignore[index]


@pytest.mark.asyncio
async def test_stopping_a_repeat_keeps_the_date_and_drops_the_recurrence(
    cache: UnifiedCache,
) -> None:
    (command,) = await _repeat(cache, None, _RECURRING_DUE)  # type: ignore[misc]
    assert command["args"] == {"id": "task-42", "due": {"date": "2026-06-29"}}  # type: ignore[index]


async def test_stopping_a_timed_repeat_keeps_its_time(cache: UnifiedCache) -> None:
    timed = {**_RECURRING_DUE, "date": "2026-06-29T09:30:00"}
    (command,) = await _repeat(cache, None, timed)  # type: ignore[misc]
    assert command["args"] == {"id": "task-42", "due": {"date": "2026-06-29T09:30:00"}}  # type: ignore[index]


@pytest.mark.asyncio
async def test_stopping_a_repeat_on_a_task_that_does_not_repeat_sends_nothing(
    cache: UnifiedCache,
) -> None:
    assert await _repeat(cache, None, {"date": "2026-06-29", "is_recurring": False}) == []
