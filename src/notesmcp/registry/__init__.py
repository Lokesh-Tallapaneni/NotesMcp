"""Provider registry: what shared code may know about a provider without importing it.

This package imports only the standard library, ``notesmcp.credentials.schema`` and
``notesmcp.core.errors`` (guarded by ``tests/registry/test_registry_package.py``).
"""

from notesmcp.registry.spec import (
    CAPABILITY_VERBS,
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SourceKind,
    SyncPolicy,
    WebhookSpec,
)

__all__ = [
    "CAPABILITY_VERBS",
    "Capability",
    "Display",
    "ProviderClass",
    "ProviderSpec",
    "SourceKind",
    "SyncPolicy",
    "WebhookSpec",
]
