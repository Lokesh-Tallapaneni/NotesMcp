"""Module-level constants for the GitHub adapter."""

from __future__ import annotations

from enum import StrEnum


class IssueState(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class CloseReason(StrEnum):
    COMPLETED = "completed"


__all__ = ["CloseReason", "IssueState"]
