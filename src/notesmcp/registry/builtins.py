"""The built-in providers, listed until discovery replaces this list (M2 step 5).

Each spec lives in its provider's folder (``sources/<name>/spec.py``).
"""

from __future__ import annotations

from notesmcp.registry.spec import ProviderSpec
from notesmcp.sources.azure.spec import AZURE_SPEC
from notesmcp.sources.blob.spec import DROPBOX_SPEC, GDRIVE_SPEC, S3_SPEC
from notesmcp.sources.github.spec import GITHUB_SPEC
from notesmcp.sources.local.spec import LOCAL_SPEC
from notesmcp.sources.notion.spec import NOTION_SPEC
from notesmcp.sources.todoist.spec import TODOIST_SPEC

# In display order (each spec's ``order``); discovery must find the same specs (test_discovery.py).
BUILTINS: tuple[ProviderSpec, ...] = (
    LOCAL_SPEC,
    GITHUB_SPEC,
    NOTION_SPEC,
    AZURE_SPEC,
    TODOIST_SPEC,
    DROPBOX_SPEC,
    S3_SPEC,
    GDRIVE_SPEC,
)

__all__ = [
    "AZURE_SPEC",
    "BUILTINS",
    "DROPBOX_SPEC",
    "GDRIVE_SPEC",
    "GITHUB_SPEC",
    "LOCAL_SPEC",
    "NOTION_SPEC",
    "S3_SPEC",
    "TODOIST_SPEC",
]
