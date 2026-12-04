"""Route helpers for the browser tests: an item edit is a PATCH to ``/api/v1/items/{id}``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

ITEM_EDITS = "**/api/v1/items/*"


def only_patch(handler: Callable[[Any], Any]) -> Callable[[Any], None]:
    """Handle the item edits and let every other request to the same URL through untouched."""

    def route(request_route: Any) -> None:
        if request_route.request.method == "PATCH":
            handler(request_route)
        else:
            request_route.continue_()

    return route
