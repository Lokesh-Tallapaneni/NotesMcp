"""Public surface of the ``core`` package.

F23 declares an explicit ``__all__`` so consumers know which symbols cross
the package boundary and which stay internal. ``core`` sits below every
other layer — nothing in ``aggregator``, ``operations``, ``web``,
``mcp_server``, ``credentials`` should reach past this file. Import through
``notesmcp.core`` for the domain surface; deep imports (e.g.
``notesmcp.core.models``) keep working for existing callers.
"""

from __future__ import annotations

from notesmcp.core.dates import parse_when, require_when
from notesmcp.core.errors import (
    AdapterError,
    AlreadyReviewedError,
    BlockedByDependenciesError,
    ConfigError,
    ConflictError,
    CredentialsLockedError,
    CredentialsUnreadableError,
    CredentialValidationError,
    CycleError,
    NotConfiguredError,
    NotesMCPError,
    NotFoundError,
    RateLimitFloorReached,
    ReadOnlyError,
    ToolError,
    ValidationError,
)
from notesmcp.core.ids import (
    ItemId,
    ProjectId,
    TagId,
    as_item_id,
    as_project_id,
    new_item_id,
    new_project_id,
    new_tag_id,
)
from notesmcp.core.models import (
    ALL_SOURCE_NAMES,
    DEFAULT_LINK_TYPE,
    LOCAL_SOURCE,
    ORDER_BY_COLUMN,
    ORDER_DIRECTION,
    Item,
    ItemQuery,
    LinkType,
    Order,
    OrderBy,
    Project,
    SourceName,
    Tag,
    is_local,
    normalize_tag_name,
    validate_body,
    validate_title,
)

__all__ = [
    "ALL_SOURCE_NAMES",
    "DEFAULT_LINK_TYPE",
    "LOCAL_SOURCE",
    "ORDER_BY_COLUMN",
    "ORDER_DIRECTION",
    "AdapterError",
    "AlreadyReviewedError",
    "BlockedByDependenciesError",
    "ConfigError",
    "ConflictError",
    "CredentialValidationError",
    "CredentialsLockedError",
    "CredentialsUnreadableError",
    "CycleError",
    "Item",
    "ItemId",
    "ItemQuery",
    "LinkType",
    "NotConfiguredError",
    "NotFoundError",
    "NotesMCPError",
    "Order",
    "OrderBy",
    "Project",
    "ProjectId",
    "RateLimitFloorReached",
    "ReadOnlyError",
    "SourceName",
    "Tag",
    "TagId",
    "ToolError",
    "ValidationError",
    "as_item_id",
    "as_project_id",
    "is_local",
    "new_item_id",
    "new_project_id",
    "new_tag_id",
    "normalize_tag_name",
    "parse_when",
    "require_when",
    "validate_body",
    "validate_title",
]
