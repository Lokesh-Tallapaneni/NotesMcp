"""env_flag is the single reader for the auth switches."""

from __future__ import annotations

import pytest

from notesmcp.security._flags import env_flag
from notesmcp.security.middleware import _is_disabled


@pytest.mark.parametrize("value", ["1", "true", "TRUE", " yes ", "on", "On"])
def test_truthy_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NM_X", value)
    assert env_flag("NM_X") is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "2", "enable"])
def test_falsy_values(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NM_X", value)
    assert env_flag("NM_X") is False


def test_unset_is_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NM_X", raising=False)
    assert env_flag("NM_X") is False


def test_every_auth_switch_accepts_the_same_spellings(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dashboard gate used to accept only '1' while the API gate also took 'true'."""
    monkeypatch.setenv("NOTESMCP_DISABLE_GATING", "true")
    assert _is_disabled() is True
    monkeypatch.setenv("NOTESMCP_DISABLE_GATING", "0")
    assert _is_disabled() is False
