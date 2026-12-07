"""TodoistSource against the shared source contract (ported from the legacy adapter conformance)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import respx
from httpx import Response
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.todoist.source import TodoistSource
from tests.providers._context import source_context
from tests.sources._conformance import SourceConformance
from tests.sources.test_todoist_source import _TASK, _sync_response

_OTHER = {**_TASK, "id": "task-43", "content": "Second"}


class TestTodoistConformance(SourceConformance):
    source_name = "todoist"
    identity = "user-uuid-1"
    expected_external_ids = frozenset({"task-42", "task-43"})

    def make_source(self, cache: UnifiedCache) -> Any:
        settings = Settings()
        settings.todoist_token = SecretStr("secret_test")
        settings.todoist_user_id = "user-uuid-1"
        return TodoistSource(source_context(cache, "todoist", settings))

    @contextmanager
    def upstream(self) -> Iterator[Any]:
        with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
            mock.post("/api/v1/sync").mock(
                return_value=Response(200, json=_sync_response([_TASK, _OTHER]))
            )
            yield mock

    @contextmanager
    def failing_upstream(self) -> Iterator[Any]:
        with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
            mock.post("/api/v1/sync").mock(return_value=Response(500, json={}))
            yield mock
