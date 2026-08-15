"""Remote-only write-through operations: comments, assignees, status, labels.

These ops target items that live on a remote source (github, todoist, azure,
notion). They each call the source provider's matching method via the
aggregator's ``_remote_write`` plumbing; a local source raises ReadOnlyError.
"""

from __future__ import annotations

from typing import Annotated, Any

from veloce import Body

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AdapterError, ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_item
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService


def _require_aggregator(svc: WriteService) -> AggregatorService:
    """Remote write-through requires the aggregator's source registry.

    Mirrors ``registry/mount.py``'s registry-time gate (``AdapterError`` with
    ``backend='multi'``) so callers see the same error code regardless of
    whether the op was reached via the registry wrapper or invoked directly.
    """
    if not isinstance(svc, AggregatorService):
        raise AdapterError(
            backend="multi",
            message="remote write-through requires multi-source aggregator",
        )
    return svc


@operation(
    name="add_comment",
    description=(
        "Append a comment to a remote item (github / todoist / azure / notion). "
        "Local items reject as read-only. Comments are append-only and not "
        "mirrored in the local cache."
    ),
    path="/api/items/{item_id}/comments",
    methods=("POST",),
    requires_aggregator=True,
)
async def add_comment(
    svc: WriteService,
    item_id: str,
    body: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Add a comment to the remote item."""
    await _require_aggregator(svc).add_comment(as_item_id(item_id), body)
    return {"ok": True}


@operation(
    name="set_assignee",
    description=(
        "REPLACE the assignee on a remote item with a single user, or clear "
        "all assignees. Destructive on GitHub: any co-assignees on the issue "
        "are dropped (GitHub treats the call as a full-set replacement). "
        "Per-source value format: github = login (e.g. 'octocat'); "
        "todoist = numeric user id; azure = user email / UPN; "
        "notion = person UUID. Pass null or empty to clear."
    ),
    path="/api/items/{item_id}/assignee",
    methods=("POST",),
    requires_aggregator=True,
)
async def set_assignee(
    svc: WriteService,
    item_id: str,
    assignee: Annotated[str | None, Body(embed=True)] = None,
) -> dict[str, Any]:
    """Set or clear the remote assignee."""
    item = await _require_aggregator(svc).set_assignee(as_item_id(item_id), assignee)
    return serialize_item(item)


@operation(
    name="set_remote_status",
    description=(
        "Set the native status on a remote item. Accepted values per source: "
        "github = completed | not_planned | reopened "
        "(REST state_reason; 'duplicate' is GraphQL-only and not accepted); "
        "azure = the System.State string from your process template "
        "(e.g. 'Active', 'Resolved', 'Closed'); "
        "notion = a Status or Select option name. "
        "Todoist has no first-class status — use mark_done / mark_undone or labels."
    ),
    path="/api/items/{item_id}/status",
    methods=("POST",),
    requires_aggregator=True,
)
async def set_remote_status(
    svc: WriteService,
    item_id: str,
    status: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Push a status string to the remote source."""
    await _require_aggregator(svc).set_remote_status(as_item_id(item_id), status)
    return {"ok": True}


@operation(
    name="add_remote_label",
    expose_as_mcp_tool=False,  # folded into manage_label; HTTP route retained
    description=(
        "Add a label/tag to a remote item AND mirror it as a local tag for "
        "filtering. Github = label name; todoist = label name; azure = tag "
        "(stored in System.Tags); notion = multi-select option on the 'Tags' "
        "property."
    ),
    path="/api/items/{item_id}/labels",
    methods=("POST",),
    requires_aggregator=True,
)
async def add_remote_label(
    svc: WriteService,
    item_id: str,
    label: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Add a remote label and mirror as local tag."""
    item = await _require_aggregator(svc).add_remote_label(as_item_id(item_id), label)
    return serialize_item(item)


@operation(
    name="remove_remote_label",
    expose_as_mcp_tool=False,  # folded into manage_label; HTTP route retained
    description=(
        "Remove a label/tag from a remote item AND drop the matching local tag. "
        "No-op if the label was not present."
    ),
    path="/api/items/{item_id}/labels/remove",
    methods=("POST",),
    requires_aggregator=True,
)
async def remove_remote_label(
    svc: WriteService,
    item_id: str,
    label: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Remove a remote label and drop the matching local tag."""
    item = await _require_aggregator(svc).remove_remote_label(as_item_id(item_id), label)
    return serialize_item(item)


@operation(
    name="manage_label",
    description=(
        "Add or remove a remote label/tag on an item, mirrored as a local tag.\n"
        "- action=add: attach the label (github/todoist label, azure System.Tags, "
        "notion 'Tags' multi-select)\n"
        "- action=remove: detach it (no-op if absent)\n"
        "Only merges the two label operations — comments, assignee, and status "
        "are separate tools. Example: {action: 'add', item_id: '...', label: 'bug'}."
    ),
    path="/api/items/{item_id}/label",
    methods=("POST",),
    requires_aggregator=True,
)
async def manage_label(
    svc: WriteService,
    item_id: str,
    action: Annotated[str, Body(embed=True)],
    label: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Consolidated label add/remove (the two label ops stay HTTP-only)."""
    agg = _require_aggregator(svc)
    iid = as_item_id(item_id)
    if action == "add":
        return serialize_item(await agg.add_remote_label(iid, label))
    if action == "remove":
        return serialize_item(await agg.remove_remote_label(iid, label))
    raise ValidationError(field="action", reason="must be one of add|remove")
