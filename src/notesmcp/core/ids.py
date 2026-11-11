"""Typed identifier NewTypes plus wire-boundary coercion helpers.

Operation handlers receive raw ``str`` identifiers from the HTTP/MCP wire.
Service methods take the ``ItemId`` / ``ProjectId`` NewTypes. These helpers
coerce at the boundary so handlers convert explicitly (documenting the trust
boundary) instead of scattering ``# type: ignore[arg-type]`` across the
operations layer. Coercion is identity at runtime — a NewType is just ``str``
— so there is no cost beyond a call.
"""

from typing import NewType

from notesmcp.core.ulid import new_ulid

ItemId = NewType("ItemId", str)
ProjectId = NewType("ProjectId", str)
TagId = NewType("TagId", str)


def _new_id() -> str:
    return new_ulid()


def new_item_id() -> ItemId:
    return ItemId(_new_id())


def new_project_id() -> ProjectId:
    return ProjectId(_new_id())


def new_tag_id() -> TagId:
    return TagId(_new_id())


def as_item_id(value: str) -> ItemId:
    """Tag a wire ``str`` as an ``ItemId`` at a handler boundary."""
    return ItemId(value)


def as_project_id(value: str | None) -> ProjectId | None:
    """Tag an optional wire ``str`` as a ``ProjectId`` (passes ``None`` through)."""
    return ProjectId(value) if value is not None else None
