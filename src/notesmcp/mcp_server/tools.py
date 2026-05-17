from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Iterable
from dataclasses import asdict
from datetime import datetime
from typing import Any, TypeVar

from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    NotFoundError,
    ValidationError,
)
from notesmcp.core.models import Item
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.dates import parse_when

logger = logging.getLogger(__name__)


class ToolError(Exception):
    """Errors surfaced from a tool to the MCP transport. Carry stable `code`."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(message)


def _serialize_item(item: Item) -> dict[str, Any]:
    d = asdict(item)
    d["tag_ids"] = sorted(d["tag_ids"])  # frozenset -> list
    for k in ("created_at", "updated_at", "done_at", "due_at", "snoozed_until"):
        v = d.get(k)
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


F = TypeVar("F", bound=Callable[..., Any])


def _wrap_errors(func: F) -> F:
    @functools.wraps(func)
    def inner(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except ValidationError as e:
            raise ToolError("validation", str(e), {"field": e.field, "reason": e.reason}) from e
        except NotFoundError as e:
            raise ToolError("not_found", str(e)) from e
        except ConflictError as e:
            raise ToolError("conflict", str(e)) from e
        except CycleError as e:
            raise ToolError("cycle_detected", str(e)) from e
        except BlockedByDependenciesError as e:
            raise ToolError(
                "blocked_by_dependencies",
                str(e),
                {"blocker_ids": list(e.blocker_ids)},
            ) from e
        except AdapterError as e:
            raise ToolError("adapter_error", str(e), {"backend": e.backend}) from e
        except ToolError:
            raise
        except Exception as e:
            logger.exception("unhandled tool error")
            raise ToolError("internal_error", str(e)) from e

    return inner  # type: ignore[return-value]


class Tools:
    """Thin facade over ItemService that maps domain errors to ToolError."""

    def __init__(self, service: ItemService) -> None:
        self._svc = service

    @_wrap_errors
    def add_item(
        self,
        *,
        title: str | None = None,
        body: str | None = None,
        project_id: str | None = None,
        tags: Iterable[str] = (),
        is_task: bool = False,
    ) -> dict[str, Any]:
        item = self._svc.add_item(
            title=title,
            body=body,
            project_id=project_id,  # type: ignore[arg-type]
            tags=list(tags),
            is_task=is_task,
        )
        return _serialize_item(item)

    @_wrap_errors
    def update_item(
        self,
        *,
        item_id: str,
        title: str | None = None,
        body: str | None = None,
        is_task: bool | None = None,
    ) -> dict[str, Any]:
        item = self._svc.update_item(
            item_id,  # type: ignore[arg-type]
            title=title,
            body=body,
            is_task=is_task,
        )
        return _serialize_item(item)

    @_wrap_errors
    def set_body(self, *, item_id: str, body: str) -> dict[str, Any]:
        return _serialize_item(self._svc.set_body(item_id, body))  # type: ignore[arg-type]

    @_wrap_errors
    def archive_item(self, *, item_id: str) -> dict[str, Any]:
        self._svc.archive_item(item_id)  # type: ignore[arg-type]
        return {"ok": True}

    @_wrap_errors
    def mark_done(self, *, item_id: str, force: bool = False) -> dict[str, Any]:
        return _serialize_item(self._svc.mark_done(item_id, force=force))  # type: ignore[arg-type]

    @_wrap_errors
    def mark_undone(self, *, item_id: str) -> dict[str, Any]:
        return _serialize_item(self._svc.mark_undone(item_id))  # type: ignore[arg-type]

    @_wrap_errors
    def snooze(self, *, item_id: str, until: str) -> dict[str, Any]:
        when = parse_when(until)
        assert when is not None
        return _serialize_item(self._svc.snooze(item_id, when))  # type: ignore[arg-type]

    @_wrap_errors
    def set_due(self, *, item_id: str, due: str | None) -> dict[str, Any]:
        return _serialize_item(self._svc.set_due(item_id, parse_when(due)))  # type: ignore[arg-type]

    @_wrap_errors
    def add_dependency(self, *, blocker_id: str, blocked_id: str) -> dict[str, Any]:
        self._svc.add_dependency(blocker_id, blocked_id)  # type: ignore[arg-type]
        return {"ok": True}


def build_tools(service: ItemService) -> Tools:
    """Construct a Tools instance bound to the given service."""
    return Tools(service)
