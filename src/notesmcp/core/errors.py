"""Project-rooted exception hierarchy."""


class NotesMCPError(Exception):
    """Base class for all NotesMCP domain errors."""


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
