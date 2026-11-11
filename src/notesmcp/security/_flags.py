"""One way to read the ``NOTESMCP_*`` on/off switches that affect authentication."""

from __future__ import annotations

import os

_TRUE = frozenset({"1", "true", "yes", "on"})


def env_flag(name: str) -> bool:
    """True when the variable is set to 1, true, yes or on (any case, surrounding space ignored)."""
    return os.environ.get(name, "").strip().lower() in _TRUE
