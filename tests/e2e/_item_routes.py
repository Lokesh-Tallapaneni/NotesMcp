"""Route helpers for the browser tests: an item edit is a PATCH to ``/api/v1/items/{id}``, and an
action on items (complete, archive, snooze...) is a POST to ``/api/v1/bulk/apply``."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

ITEM_EDITS = re.compile(r".*/api/v1/(items/[^/?]+|bulk/apply)(\?.*)?$")


def only_edits(handler: Callable[[Any], Any]) -> Callable[[Any], None]:
    """Handle the item edits and actions; let every other request to the same URLs through."""

    def route(request_route: Any) -> None:
        request = request_route.request
        if request.method == "PATCH" or (
            request.method == "POST" and request.url.split("?")[0].endswith("/bulk/apply")
        ):
            handler(request_route)
        else:
            request_route.continue_()

    return route
