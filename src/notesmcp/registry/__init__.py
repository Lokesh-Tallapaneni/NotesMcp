"""Provider registry: what shared code may know about a provider without importing it.

This package imports only the standard library, ``notesmcp.credentials.schema`` and
``notesmcp.core.errors`` (guarded by ``tests/registry/test_registry_package.py``).
"""

from notesmcp.registry.spec import (
    Capability,
    Display,
    ProviderClass,
    ProviderSpec,
    SyncPolicy,
    WebhookSpec,
)

__all__ = [
    "Capability",
    "Display",
    "ProviderClass",
    "ProviderSpec",
    "SyncPolicy",
    "WebhookSpec",
]
