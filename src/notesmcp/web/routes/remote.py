"""Remote-only write-through operations: comments, assignees, status, labels.

These ops target items that live on a remote source (github, todoist, azure,
notion). They each call the source provider's matching method via the
aggregator's ``_remote_write`` plumbing; a local source raises ReadOnlyError.
"""

from __future__ import annotations

from typing import Annotated

from veloce import APIRouter, Body, Request

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.operations.serialization import serialize_item
from notesmcp.web.guards import require_aggregator
from notesmcp.web.schemas import ItemResponse, OkResponse

router = APIRouter(tags=["remote"])


@router.post(
    "/api/items/{item_id}/comments",
    response_model=OkResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Append a comment to a remote item (github / todoist / azure / notion). "
        "Local items reject as read-only. Comments are append-only and not "
        "mirrored in the local cache."
    ),
)
async def add_comment(
    request: Request,
    item_id: str,
    body: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Add a comment to the remote item."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="add_comment"
    )
    await svc.add_comment(as_item_id(item_id), body)
    return OkResponse()


@router.post(
    "/api/items/{item_id}/assignee",
    response_model=ItemResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "REPLACE the assignee on a remote item with a single user, or clear "
        "all assignees. Destructive on GitHub: any co-assignees on the issue "
        "are dropped (GitHub treats the call as a full-set replacement). "
        "Per-source value format: github = login (e.g. 'octocat'); "
        "todoist = numeric user id; azure = user email / UPN; "
        "notion = person UUID. Pass null or empty to clear."
    ),
)
async def set_assignee(
    request: Request,
    item_id: str,
    assignee: Annotated[str | None, Body(embed=True)] = None,
) -> ItemResponse:
    """Set or clear the remote assignee."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="set_assignee"
    )
    item = await svc.set_assignee(as_item_id(item_id), assignee)
    return serialize_item(item)


@router.post(
    "/api/items/{item_id}/status",
    response_model=OkResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Set the native status on a remote item. Accepted values per source: "
        "github = completed | not_planned | reopened "
        "(REST state_reason; 'duplicate' is GraphQL-only and not accepted); "
        "azure = the System.State string from your process template "
        "(e.g. 'Active', 'Resolved', 'Closed'); "
        "notion = a Status or Select option name. "
        "Todoist has no first-class status — use mark_done / mark_undone or labels."
    ),
)
async def set_remote_status(
    request: Request,
    item_id: str,
    status: Annotated[str, Body(embed=True)],
) -> OkResponse:
    """Push a status string to the remote source."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="set_remote_status"
    )
    await svc.set_remote_status(as_item_id(item_id), status)
    return OkResponse()


# HTTP-only (folded into manage_label on the MCP surface).
@router.post("/api/items/{item_id}/labels", response_model=ItemResponse)
async def add_remote_label(
    request: Request,
    item_id: str,
    label: Annotated[str, Body(embed=True)],
) -> ItemResponse:
    """Add a remote label and mirror as local tag."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="add_remote_label"
    )
    item = await svc.add_remote_label(as_item_id(item_id), label)
    return serialize_item(item)


# HTTP-only (folded into manage_label on the MCP surface).
@router.post("/api/items/{item_id}/labels/remove", response_model=ItemResponse)
async def remove_remote_label(
    request: Request,
    item_id: str,
    label: Annotated[str, Body(embed=True)],
) -> ItemResponse:
    """Remove a remote label and drop the matching local tag."""
    svc: AggregatorService = require_aggregator(
        request.app.state.service, what="remove_remote_label"
    )
    item = await svc.remove_remote_label(as_item_id(item_id), label)
    return serialize_item(item)


@router.post(
    "/api/items/{item_id}/label",
    response_model=ItemResponse,
    expose_as_mcp_tool=True,
    mcp_description=(
        "Add or remove a remote label/tag on an item, mirrored as a local tag.\n"
        "- action=add: attach the label (github/todoist label, azure System.Tags, "
        "notion 'Tags' multi-select)\n"
        "- action=remove: detach it (no-op if absent)\n"
        "Only merges the two label operations — comments, assignee, and status "
        "are separate tools. Example: {action: 'add', item_id: '...', label: 'bug'}."
    ),
)
async def manage_label(
    request: Request,
    item_id: str,
    action: Annotated[str, Body(embed=True)],
    label: Annotated[str, Body(embed=True)],
) -> ItemResponse:
    """Consolidated label add/remove (the two label ops stay HTTP-only)."""
    agg: AggregatorService = require_aggregator(
        request.app.state.service, what="manage_label"
    )
    iid = as_item_id(item_id)
    if action == "add":
        return serialize_item(await agg.add_remote_label(iid, label))
    if action == "remove":
        return serialize_item(await agg.remove_remote_label(iid, label))
    raise ValidationError(field="action", reason="must be one of add|remove")


__all__ = ["router"]
