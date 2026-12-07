"""Hooks and scheduled jobs: each file here declares a HookSpec (on_sync) or a JobSpec (every)."""

from notesmcp.core.sync_changes import SyncChanges
from notesmcp.hooks.contract import (
    BodyChanged,
    HookContext,
    HookSpec,
    JobContext,
    JobSpec,
    Maintenance,
    SourceChanged,
    SyncFinished,
    every,
    on_body_changed,
    on_source,
    on_sync,
)

__all__ = [
    "BodyChanged",
    "HookContext",
    "HookSpec",
    "JobContext",
    "JobSpec",
    "Maintenance",
    "SourceChanged",
    "SyncChanges",
    "SyncFinished",
    "every",
    "on_body_changed",
    "on_source",
    "on_sync",
]
