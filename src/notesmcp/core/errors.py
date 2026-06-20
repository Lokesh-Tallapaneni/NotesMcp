"""Project-rooted exception hierarchy."""

from typing import Any


class NotesMCPError(Exception):
    """Base class for all NotesMCP domain errors."""


class ToolError(Exception):
    """Stable {code, message, details} shape used across MCP and HTTP transports."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(message)


class NotFoundError(NotesMCPError):
    """Requested entity does not exist."""


class ConflictError(NotesMCPError):
    """Operation would violate uniqueness or ambiguity constraint."""


class ValidationError(NotesMCPError):
    """Boundary validation failed for a specific field."""

    def __init__(self, *, field: str, reason: str) -> None:
        self.field = field
        self.reason = reason
        super().__init__(f"{field}: {reason}")


class CycleError(NotesMCPError):
    """Operation would create a cycle in project tree or dependency graph."""


class BlockedByDependenciesError(NotesMCPError):
    """Task cannot be marked done because blockers are unresolved."""

    def __init__(self, *, blocker_ids: tuple[str, ...]) -> None:
        self.blocker_ids = blocker_ids
        super().__init__(f"blocked by {len(blocker_ids)} unresolved dependencies")


class AdapterError(NotesMCPError):
    """Storage backend failed."""

    def __init__(self, *, backend: str, message: str) -> None:
        self.backend = backend
        super().__init__(f"[{backend}] {message}")


class ConfigError(NotesMCPError):
    """Required configuration is missing or invalid at startup."""


__all__ = [
    "AdapterError",
    "BlockedByDependenciesError",
    "ConfigError",
    "ConflictError",
    "CycleError",
    "NotFoundError",
    "NotesMCPError",
    "ReadOnlyError",  # noqa: F822 — exported via __getattr__ (PEP 562)
    "ToolError",
    "ValidationError",
]


# Lazy re-export: aggregator.errors imports NotesMCPError from here, so a top-level
# import would be circular. PEP 562 __getattr__ defers the import until first access.
def __getattr__(name: str) -> object:
    if name == "ReadOnlyError":
        from notesmcp.aggregator.errors import ReadOnlyError

        return ReadOnlyError
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
