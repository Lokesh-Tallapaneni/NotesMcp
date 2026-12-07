"""Typed identifier NewTypes plus wire-boundary coercion helpers.

Operation handlers receive raw ``str`` identifiers from the HTTP/MCP wire.
Service methods take the ``ItemId`` / ``ProjectId`` NewTypes. These helpers
coerce at the boundary so handlers convert explicitly (documenting the trust
boundary) instead of scattering ``# type: ignore[arg-type]`` across the
operations layer. Coercion is identity at runtime — a NewType is just ``str``
— so there is no cost beyond a call.
"""

from collections.abc import Iterable
from typing import NewType

from notesmcp.core.errors import ValidationError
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


def as_item_ids(values: Iterable[str], *, field: str = "ids") -> list[ItemId]:
    """Tag a repeated wire parameter as ``ItemId``s; a comma means a list sent as one value.

    Ids never contain a comma, so ``ids=a,b`` would silently match nothing; it is refused and
    the caller told to repeat the parameter.
    """
    ids = [ItemId(v) for v in values]
    if any("," in i for i in ids):
        raise ValidationError(field=field, reason="repeat the parameter for each id (ids=a&ids=b)")
    return ids


def as_project_id(value: str | None) -> ProjectId | None:
    """Tag an optional wire ``str`` as a ``ProjectId``; ``None`` and ``""`` mean no project."""
    return ProjectId(value) if value else None
