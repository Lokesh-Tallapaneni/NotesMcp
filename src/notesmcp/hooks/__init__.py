"""Sync hooks: each file here declares a ``HookSpec`` that runs after a sync (``on_sync``)."""

from notesmcp.core.sync_changes import SyncChanges
from notesmcp.hooks.contract import HookContext, HookSpec, SyncFinished, on_sync

__all__ = ["HookContext", "HookSpec", "SyncChanges", "SyncFinished", "on_sync"]
