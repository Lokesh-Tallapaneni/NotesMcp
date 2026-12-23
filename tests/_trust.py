"""Apply changed security switches to an app that already exists, as a restart would.

The app reads them from Settings once (create_app); a test that sets one afterwards applies it
here, the way an operator changes a setting and restarts the server.
"""

from __future__ import annotations

from typing import Any

from notesmcp.config import Settings
from notesmcp.security.trust import TrustPolicy


def apply_switches(app: Any) -> None:
    """Rebuild ``app``'s trust policy from the settings as they are now."""
    app.state.trust_policy = TrustPolicy.from_settings(Settings())


def app_with_switches() -> Any:
    """A stand-in app holding only the policy the current settings describe (build_server)."""
    from types import SimpleNamespace

    return SimpleNamespace(
        state=SimpleNamespace(trust_policy=TrustPolicy.from_settings(Settings()))
    )
