"""Remote-only write-through operations: comments, assignees, status, labels.

These ops target items that live on a remote source (github, todoist, azure,
notion). They each call the source provider's matching method via the
aggregator's ``_remote_write`` plumbing; a local source raises ReadOnlyError.
"""

from __future__ import annotations

from typing import Annotated, Literal

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.core.ids import as_item_id
from notesmcp.operations.serialization import serialize_item
from notesmcp.services.item_updates import parse_expected
from notesmcp.web.deps import get_aggregator
from notesmcp.web.schemas import ItemResponse, OkResponse

router = APIRouter(prefix="/items", tags=["remote"])


@router.post(
    "/{item_id}/comments",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Append a comment to a remote item (github / todoist / azure / notion). "
        "Local items reject as read-only. Comments are append-only and not "
        "mirrored in the local cache. Pass idempotency_key so a retried call does not post "
        "the comment twice (same key with a different body is refused with 409). "
        "Pass expected_updated_at (the item's updated_at as you last read it) to refuse the write "
        "with a 409 conflict if the item changed since."
    ),
)
async def add_comment(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    body: Annotated[str, Body(embed=True)],
    idempotency_key: Annotated[str | None, Body(None, embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> OkResponse:
    """Add a comment to the remote item; a repeated ``idempotency_key`` posts nothing new."""
    await svc.add_comment(
        as_item_id(item_id),
        body,
        idempotency_key=idempotency_key,
        expected_updated_at=parse_expected(expected_updated_at),
    )
    return OkResponse()


@router.post(
    "/{item_id}/assignee",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Set who an item is assigned to. On a local item it is free text (a name, up to 100 "
        "characters). On a remote item it REPLACES the assignee with a single user, or clears "
        "all assignees. Destructive on GitHub: any co-assignees on the issue "
        "are dropped (GitHub treats the call as a full-set replacement). "
        "Per-source value format: github = login (e.g. 'octocat'); "
        "todoist = numeric user id; azure = user email / UPN; "
        "notion = person UUID. Pass null or empty to clear. "
        "Pass expected_updated_at (the item's updated_at as you last read it) to refuse the write "
        "with a 409 conflict if the item changed since."
    ),
)
async def set_assignee(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    assignee: Annotated[str | None, Body(embed=True)] = None,
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Set or clear the assignee (local free text, or the remote source's user)."""
    item = await svc.set_assignee(
        as_item_id(item_id), assignee, expected_updated_at=parse_expected(expected_updated_at)
    )
    return serialize_item(item)


@router.post(
    "/{item_id}/status",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Set the native status on a remote item. Accepted values per source: "
        "github = completed | not_planned | reopened "
        "(REST state_reason; 'duplicate' is GraphQL-only and not accepted); "
        "azure = the System.State string from your process template "
        "(e.g. 'Active', 'Resolved', 'Closed'); "
        "notion = a Status or Select option name. "
        "Todoist has no first-class status — use mark_done / mark_undone or labels. "
        "Pass expected_updated_at (the item's updated_at as you last read it) to refuse the write "
        "with a 409 conflict if the item changed since."
    ),
)
async def set_remote_status(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    status: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> OkResponse:
    """Push a status string to the remote source."""
    await svc.set_remote_status(
        as_item_id(item_id), status, expected_updated_at=parse_expected(expected_updated_at)
    )
    return OkResponse()


@router.post(
    "/{item_id}/label",
    expose_as_mcp_tool=True,
    mcp_description=(
        "Add or remove a remote label/tag on an item, mirrored as a local tag.\n"
        "- action=add: attach the label (github/todoist label, azure System.Tags, "
        "notion 'Tags' multi-select)\n"
        "- action=remove: detach it (no-op if absent)\n"
        "Only merges the two label operations — comments, assignee, and status "
        "are separate tools. Example: {action: 'add', item_id: '...', label: 'bug'}. "
        "Pass expected_updated_at (the item's updated_at as you last read it) to refuse the write "
        "with a 409 conflict if the item changed since."
    ),
)
async def manage_label(
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
    item_id: str,
    action: Annotated[Literal["add", "remove"], Body(embed=True)],
    label: Annotated[str, Body(embed=True)],
    expected_updated_at: Annotated[str | None, Body(None, embed=True)] = None,
) -> ItemResponse:
    """Consolidated label add/remove (the two label ops stay HTTP-only)."""
    iid = as_item_id(item_id)
    expected = parse_expected(expected_updated_at)
    if action == "add":
        return serialize_item(await svc.add_remote_label(iid, label, expected_updated_at=expected))
    # action == "remove" — Literal narrows the exhaustive set.
    return serialize_item(await svc.remove_remote_label(iid, label, expected_updated_at=expected))


__all__ = ["router"]
