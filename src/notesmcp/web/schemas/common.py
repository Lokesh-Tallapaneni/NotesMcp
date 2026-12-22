"""Small replies every domain shares: ok, ok with a detail, the error shape and a list page."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, Self

from pydantic import Field

from notesmcp.web.schemas._base import WireModel


class OkResponse(WireModel):
    """``{ok: True}`` — the standard no-body-needed success reply."""

    ok: bool = True


class ErrorResponse(WireModel):
    """Every error body: ``{code, message, details}``; ``details`` is ``{}`` when empty."""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class OkDetailResponse(WireModel):
    """``{ok: True, detail: ...}`` — success reply carrying a short message."""

    ok: bool = True
    detail: str


class PageFields(WireModel):
    """What every list answers beside ``items``: the cursor to the next page (null on the last),
    ``limit``, and the total when it is cheap to count.

    ``limit`` is the most this page can hold: the asked size clipped to the route's cap, the cap
    of a list answered in one capped page, or the count of a list always answered whole.
    """

    next_cursor: str | None
    limit: int
    total: int | None = None

    @classmethod
    def paged(cls, page: PageLike, **fields: Any) -> Self:
        """This response for one window of a list: ``page``'s cursor, limit and total."""
        return cls(next_cursor=page.next_cursor, limit=page.limit, total=page.total, **fields)

    @classmethod
    def whole(cls, items: Sequence[Any], **fields: Any) -> Self:
        """This response for a list always answered in one page: ``items`` is all of it."""
        fields["items"] = items
        return cls(next_cursor=None, limit=len(items), total=len(items), **fields)


class PageLike(Protocol):
    """What ``PageFields.paged`` reads from a window of a list."""

    @property
    def next_cursor(self) -> str | None: ...
    @property
    def limit(self) -> int: ...
    @property
    def total(self) -> int | None: ...
