"""Bulk mutation operations across the aggregator."""

from __future__ import annotations

from typing import Annotated, Any, Literal, TypedDict

from veloce import APIRouter, Body, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.bulk import BulkResult
from notesmcp.core.dates import require_when
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_project_id
from notesmcp.core.models import ItemQuery, PriorityLevel
from notesmcp.services.guards import require_source
from notesmcp.services.item_queries import resolve_tag_ids
from notesmcp.services.plans import resolve_day
from notesmcp.services.priorities import check_priority
from notesmcp.web.api._responses import create_once, request_idempotency_key, sent_fields
from notesmcp.web.deps import Agg, Flag, needs_scope, read_flag
from notesmcp.web.schemas import (
    BulkResultResponse,
    ItemQueryRequest,
)
from notesmcp.web.serialization import serialize_bulk_result

router = APIRouter(prefix="/items", tags=["items"])

# MCP tool bodies stay flat `Body(embed=True)` params: a BaseModel body would nest the
# arguments under `body: {...}` on the wire.


def _refuse_blank(field: str, value: str | None) -> None:
    """Null clears, as on the single edit; a blank value is refused rather than read as null."""
    if value is not None and not value.strip():
        raise ValidationError(field=field, reason="send null to clear it")


_Action = Literal[
    "archive",
    "restore",
    "snooze",
    "wake",
    "tag",
    "complete",
    "reopen",
    "move",
    "set_due",
    "assign",
    "set_priority",
    "plan",
    "pin",
    "unpin",
]
# The field each action changes; it must be sent (null clears), so a forgotten field never
# clears it on every picked item.
_CHANGES = {"set_due": "due", "assign": "assignee", "set_priority": "priority", "plan": "plan"}


class _Pick(TypedDict):
    query: ItemQuery | None
    ids: list[str] | None
    source: str | None
    limit: int | None


@router.post(
    "/bulk",
    dependencies=[needs_scope("write")],
    expose_as_mcp_tool=True,
    summary="Bulk update items",
    mcp_annotations={"destructiveHint": True},
    mcp_description=(
        "One action on items picked by ids or query (find_items filters): archive/restore, "
        "snooze (until)/wake, complete/reopen, pin/unpin, tag (add_tags/remove_tags), move "
        "(project_id), set_due (due), assign (assignee), set_priority (priority), plan (plan, "
        "plan_evening); null clears. Over 1000 is refused unless query.limit takes N. "
        "Each result has previous (old value) or an error (then skipped). "
        "idempotency_key: a retry answers the first result."
    ),
)
async def bulk_update_items(
    request: Request,
    action: Annotated[_Action, Body(embed=True)],
    svc: Agg,
    ids: Annotated[list[str] | None, Body(None, embed=True)] = None,
    query: Annotated[ItemQueryRequest | None, Body(None, embed=True)] = None,
    until: Annotated[str | None, Body(None, embed=True)] = None,
    due: Annotated[str | None, Body(None, embed=True)] = None,
    add_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    remove_tags: Annotated[list[str] | None, Body(None, embed=True)] = None,
    project_id: Annotated[str | None, Body(None, embed=True)] = None,
    assignee: Annotated[str | None, Body(None, embed=True)] = None,
    priority: Annotated[PriorityLevel | None, Body(None, embed=True)] = None,
    plan: Annotated[str | None, Body(None, embed=True)] = None,
    plan_evening: Annotated[Flag, Body(False, embed=True)] = False,
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
) -> BulkResultResponse:
    """One action on the items named by ``ids`` or matched by ``query``, a result per item.

    Each field is named as on the single edit (``PATCH /items/{id}``), so one vocabulary covers
    both."""
    if (ids is None) == (query is None):
        raise ValidationError(field="ids", reason="send exactly one of ids or query")
    changed = _CHANGES.get(action)
    if changed is not None and changed not in await sent_fields(request):
        raise ValidationError(field=changed, reason=f"required for action={action}; null clears")
    q: ItemQuery | None = None
    source: str | None = None
    limit: int | None = None
    if query is not None:
        tag_ids = (
            await resolve_tag_ids(svc, query.tag_ids, query.tags, check_ids=False)
            if query.tags
            else None
        )
        q, source = query.to_domain(svc.local_day, tag_ids)
        require_source(svc, source)
        limit = q.limit if "limit" in query.model_fields_set else None
    pick: _Pick = {"query": q, "ids": ids, "source": source, "limit": limit}
    changes: dict[str, Any] = {
        "until": until,
        "due": due,
        "add_tags": add_tags,
        "remove_tags": remove_tags,
        "project_id": project_id,
        "assignee": assignee,
        "priority": priority,
        "plan": plan,
        "plan_evening": read_flag(plan_evening, "plan_evening", default=False),
    }

    async def run() -> BulkResultResponse:
        return serialize_bulk_result(await _apply(svc, action, pick, **changes))

    picked = query.model_dump(mode="json", exclude_unset=True) if query is not None else None
    return await create_once(
        svc,
        BulkResultResponse,
        kind="item_bulk",
        key=request_idempotency_key(request, idempotency_key),
        fields={"action": action, "ids": ids, "query": picked, **changes},
        create=run,
        id_of=lambda _: action,
        atomic=False,
    )


async def _apply(
    svc: AggregatorService,
    action: _Action,
    pick: _Pick,
    *,
    until: str | None,
    due: str | None,
    add_tags: list[str] | None,
    remove_tags: list[str] | None,
    project_id: str | None,
    assignee: str | None,
    priority: str | None,
    plan: str | None,
    plan_evening: bool,
) -> BulkResult:
    """Run one bulk action; each provider write happens here, outside any one transaction."""
    if action == "archive":
        return await svc.bulk_archive(**pick)
    elif action == "restore":
        return await svc.bulk_restore(**pick)
    elif action == "snooze":
        if not until:
            raise ValidationError(field="until", reason="required for action=snooze")
        return await svc.bulk_snooze(until=require_when("until", until, day=svc.local_day), **pick)
    elif action == "wake":
        return await svc.bulk_wake(**pick)
    elif action == "complete":
        return await svc.bulk_complete(**pick)
    elif action == "reopen":
        return await svc.bulk_reopen(**pick)
    elif action == "move":
        _refuse_blank("project_id", project_id)
        return await svc.bulk_move(project_id=as_project_id(project_id), **pick)
    elif action == "set_due":
        _refuse_blank("due", due)
        return await svc.bulk_set_due(
            due=require_when("due", due, day=svc.local_day) if due else None, **pick
        )
    elif action == "assign":
        _refuse_blank("assignee", assignee)
        return await svc.bulk_assign(assignee=assignee, **pick)
    elif action == "set_priority":
        check_priority(priority)
        return await svc.bulk_set_priority(priority=priority, **pick)
    elif action == "plan":
        _refuse_blank("plan", plan)
        day = resolve_day(plan, svc.local_day.today()).isoformat() if plan else None
        return await svc.bulk_plan(day=day, evening=plan_evening, **pick)
    elif action in ("pin", "unpin"):
        return await svc.bulk_pin(pinned=action == "pin", **pick)
    else:  # action == "tag" — Literal narrows the exhaustive set.
        if not add_tags and not remove_tags:
            raise ValidationError(
                field="add_tags", reason="add_tags or remove_tags is required for action=tag"
            )
        return await svc.bulk_tag(
            add=tuple(add_tags or ()), remove=tuple(remove_tags or ()), **pick
        )


__all__ = ["router"]
