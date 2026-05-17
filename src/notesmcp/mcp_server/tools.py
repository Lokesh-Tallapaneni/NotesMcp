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


def build_tools(service: ItemService) -> Tools:
    """Construct a Tools instance bound to the given service."""
    return Tools(service)
