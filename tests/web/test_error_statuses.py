"""Which domain errors carry an HTTP status, and which exceptions sit outside NotesMCPError.

Every module under notesmcp is imported, then the class tree is walked, so a new error class
anywhere is seen without a hand list of modules.
"""

from __future__ import annotations

import importlib
import pkgutil

import notesmcp
from notesmcp.core.errors import NotesMCPError

SERVICE_EXCEPTIONS = frozenset(
    {
        "notesmcp.core.errors.UnknownSourceError",
        "notesmcp.core.errors.PasswordRefused",
        "notesmcp.core.errors.RotationRefused",
        "notesmcp.core.errors.InvalidAttachmentId",
        "notesmcp.core.errors.AttachmentFetchFailed",
        "notesmcp.core.errors.WebhookRefused",
    }
)
# Outside the hierarchy on purpose: a private rule-check signal.
# RuleError is a record-check result; the agent_sessions ones are signals between a runtime's
# thread and the supervisor, which turns them into turn outcomes, or (KeyRefusedError) a CLI exit;
# none reaches a route.
OUTSIDE_BY_DESIGN = frozenset(
    {
        "notesmcp.core.record_values.RuleError",
        "notesmcp.agent_sessions.process.ChildExitedError",
        "notesmcp.agent_sessions.runtime.TurnError",
        "notesmcp.agent_sessions.listen.KeyRefusedError",
        "notesmcp.agent_sessions.runtimes._jsonrpc.RpcError",
        "notesmcp.agent_sessions.runtimes.opencode.server.ApiError",
        # Stops a worker's write block once another server holds the agents; never reaches a route.
        "notesmcp.agent_sessions.managed.ClaimLostError",
        # Rolls back a post when one recipient's backlog is full; insert_post answers False.
        "notesmcp.cache._agent_chat_posts._BacklogFull",
        # Why a file cannot be shown; read_content answers it as UnreadableFileError.
        "notesmcp.services.attachment_content._Unreadable",
    }
)


def _qualname(cls: type) -> str:
    return f"{cls.__module__}.{cls.__name__}"


def _import_everything() -> None:
    for info in pkgutil.walk_packages(notesmcp.__path__, "notesmcp."):
        importlib.import_module(info.name)


def _subclasses(root: type) -> set[type]:
    found: set[type] = set()
    stack = list(root.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls not in found:
            found.add(cls)
            stack.extend(cls.__subclasses__())
    return found


def _domain_errors() -> set[type]:
    _import_everything()
    return {c for c in _subclasses(NotesMCPError) if c.__module__.startswith("notesmcp.")}


def _exceptions_outside_the_hierarchy() -> set[str]:
    _import_everything()
    return {
        _qualname(c)
        for c in _subclasses(Exception)
        if c.__module__.startswith("notesmcp.") and not issubclass(c, NotesMCPError)
    }


def test_the_exceptions_outside_notes_mcp_error_are_the_known_ones() -> None:
    assert _exceptions_outside_the_hierarchy() == OUTSIDE_BY_DESIGN


def test_every_domain_error_has_a_status_and_a_code() -> None:
    missing = {
        _qualname(c)
        for c in _domain_errors()
        if not hasattr(c, "status") or not getattr(c, "code", None)
    }
    assert missing == set()


def test_service_exceptions_are_domain_errors() -> None:
    assert _exceptions_outside_the_hierarchy() & SERVICE_EXCEPTIONS == set()
