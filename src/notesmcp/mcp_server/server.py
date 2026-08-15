"""Thin compat shim — ``build_mcp_app`` now delegates to ``create_app``.

There is ONE app builder in the codebase (``notesmcp.web.app.create_app``).
Both modes — stdio and web — build the same app; only ``mount_mcp``'s
transport arg differs, and that decision lives in ``entrypoint``.

This module still exports ``build_mcp_app`` because tests import it to
spin up an app instance with an in-memory service. It's a one-liner
alias — no separate builder to keep in sync.
"""

from __future__ import annotations

from veloce import Veloce

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService
from notesmcp.web.app import create_app

WriteService = ItemService | AggregatorService


def build_mcp_app(service: WriteService) -> Veloce:
    """Build the Veloce app — same as ``create_app(service=service)``.

    Kept as an alias so ``tests/mcp_server/*.py`` don't need updating.
    Prefer ``create_app`` in new code.
    """
    return create_app(service=service)
