"""Hooks and scheduled jobs: each file here declares a HookSpec (on_sync) or a JobSpec (every)."""

from notesmcp.core.sync_changes import SyncChanges
from notesmcp.hooks.contract import (
    HookContext,
    HookSpec,
    JobContext,
    JobSpec,
    Maintenance,
    SyncFinished,
    every,
    on_sync,
)

__all__ = [
    "HookContext",
    "HookSpec",
    "JobContext",
    "JobSpec",
    "Maintenance",
    "SyncChanges",
    "SyncFinished",
    "every",
    "on_sync",
]
