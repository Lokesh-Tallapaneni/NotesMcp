"""Response headers every write route shares: 201 + Location on a create, ETag, If-Match."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, TypeVar

from pydantic import BaseModel
from veloce import Request, Response, after_this_request

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import StaleWriteError, ValidationError
from notesmcp.security.scope import current_actor

_M = TypeVar("_M", bound=BaseModel)


def answer_created(location: str | None = None) -> None:
    """Answer 201, with ``Location`` naming the new resource when it has its own URL."""

    def _set(response: Response) -> Response:
        response.status_code = 201
        if location:
            response.headers["Location"] = location
        return response

    after_this_request(_set)


def send_etag(updated_at: str) -> None:
    """Answer with ``ETag: "<updated_at>"``, the value If-Match (or expected_updated_at) takes."""
    tag = f'"{updated_at}"'

    def _set(response: Response) -> Response:
        response.headers["ETag"] = tag
        return response

    after_this_request(_set)


def if_match(request: Request) -> str | None:
    """The updated_at an ``If-Match`` header names; None when absent or ``*``."""
    header = request.headers.get("if-match")
    if header is None or header.strip() == "*":
        return None
    value = header.strip().removeprefix("W/")
    if len(value) < 2 or value[0] != '"' or value[-1] != '"' or "," in value:
        raise ValidationError(field="If-Match", reason="one quoted ETag read from this resource")
    return value[1:-1]


def expected_version(request: Request, expected_updated_at: str | None) -> tuple[str | None, bool]:
    """The version a write must match, and whether it came from ``If-Match`` (a 412, not a 409)."""
    header = if_match(request)
    if header is None:
        return expected_updated_at, False
    if expected_updated_at and expected_updated_at != header:
        raise ValidationError(
            field="expected_updated_at", reason="differs from the If-Match header"
        )
    return header, True


@asynccontextmanager
async def version_checked(from_header: bool) -> AsyncIterator[None]:
    """A stale write is a 409, or a 412 when the version came from ``If-Match``."""
    try:
        yield
    except StaleWriteError as stale:
        if not from_header:
            raise
        raise stale.as_precondition() from stale


async def sent_fields(request: Request) -> frozenset[str]:
    """The body fields the caller sent, so a PATCH tells ``null`` (clear) from absent (keep).

    Over MCP the body is the tool's arguments, which also carry the path parameters.
    """
    body = await request.json()
    return frozenset(body) if isinstance(body, dict) else frozenset()


def request_idempotency_key(request: Request, body_key: str | None) -> str | None:
    """The ``Idempotency-Key`` header, or the ``idempotency_key`` body field (for MCP)."""
    header = request.headers.get("idempotency-key")
    if header is None:
        return body_key
    if body_key is not None and body_key != header:
        raise ValidationError(
            field="idempotency_key", reason="differs from the Idempotency-Key header"
        )
    return header


async def create_once(
    agg: AggregatorService,
    model: type[_M],
    *,
    kind: str,
    key: str | None,
    fields: dict[str, Any],
    create: Callable[[], Awaitable[_M]],
    id_of: Callable[[_M], str],
    atomic: bool = True,
) -> _M:
    """Run a create once per idempotency key; a repeat answers what the first call answered.

    ``atomic=False`` is for work that cannot run in one transaction (see ``run_once_at_least``).
    """
    if key is None:
        return await create()

    async def run() -> tuple[str, str]:
        made = await create()
        return id_of(made), made.model_dump_json()

    once = agg.run_once if atomic else agg.run_once_at_least
    return model.model_validate_json(await once(kind, key, fields, run))


def current_author() -> str:
    """Who to name as the author of what this request writes; ``system`` off a request."""
    actor = current_actor()
    return actor.label if actor is not None else "system"


__all__ = [
    "answer_created",
    "create_once",
    "current_author",
    "expected_version",
    "if_match",
    "request_idempotency_key",
    "send_etag",
    "version_checked",
]
