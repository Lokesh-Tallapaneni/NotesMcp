"""Which domain errors carry an HTTP status, and which exceptions sit outside NotesMCPError.

Every module under notesmcp is imported, then the class tree is walked, so a new error class
anywhere is seen without a hand list of modules.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest

import notesmcp
from notesmcp.core.errors import NotesMCPError

# Today these answer a bare 500 or rely on their own handler in web/errors.py.
WITHOUT_STATUS = frozenset(
    {
        "notesmcp.core.errors.ConfigError",
        "notesmcp.core.errors.RateLimitFloorReached",
        "notesmcp.core.errors.CredentialsLockedError",
        "notesmcp.core.errors.CredentialsUnreadableError",
        "notesmcp.core.errors.CredentialValidationError",
        "notesmcp.security.errors.SecurityError",
        "notesmcp.security.errors.Forbidden",
        "notesmcp.security.errors.SessionExpired",
        "notesmcp.security.scope.ScopeError",
    }
)
SERVICE_EXCEPTIONS = frozenset(
    {
        "notesmcp.services.guards.UnknownSourceError",
        "notesmcp.services.settings.PasswordRefused",
        "notesmcp.services.settings.RotationRefused",
        "notesmcp.services.sources.InvalidAttachmentId",
        "notesmcp.services.sources.AzureUnconfigured",
        "notesmcp.services.sources.AttachmentFetchFailed",
        "notesmcp.services.webhooks.WebhookRefused",
    }
)
# Outside the hierarchy on purpose: a transport error shape and a private rule-check signal.
OUTSIDE_BY_DESIGN = frozenset(
    {"notesmcp.core.errors.ToolError", "notesmcp.core.record_model._RuleError"}
)
PHASE_3A = pytest.mark.xfail(strict=True, reason="flips in phase 3a: one NotesMCPError handler")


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


def test_the_domain_errors_without_a_status_are_the_known_ones() -> None:
    assert {_qualname(c) for c in _domain_errors() if not hasattr(c, "status")} == WITHOUT_STATUS


def test_the_exceptions_outside_notes_mcp_error_are_the_known_ones() -> None:
    assert _exceptions_outside_the_hierarchy() == SERVICE_EXCEPTIONS | OUTSIDE_BY_DESIGN


@PHASE_3A
def test_every_domain_error_has_a_status_and_a_code() -> None:
    missing = {
        _qualname(c)
        for c in _domain_errors()
        if not hasattr(c, "status") or not getattr(c, "code", None)
    }
    assert missing == set()


@PHASE_3A
def test_service_exceptions_are_domain_errors() -> None:
    assert _exceptions_outside_the_hierarchy() & SERVICE_EXCEPTIONS == set()
