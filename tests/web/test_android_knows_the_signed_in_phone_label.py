"""The phone tells a password sign-in from a paired phone by the key's label, so both name it alike.

Signing out every browser also ends a phone key got with the password; the app warns, and then
signs itself out, only when its own key carries that label.
"""

from __future__ import annotations

import re
from pathlib import Path

from notesmcp.services.connect_phone import SIGNED_IN_PHONE_LABEL

MODEL = (
    Path(__file__).resolve().parents[2]
    / "android/app/src/main/kotlin/app/notesmcp/android/domain/model/ReadModels.kt"
)


def test_the_app_names_a_password_phone_key_as_the_server_does() -> None:
    found = re.search(r'SIGNED_IN_PHONE_LABEL = "([^"]*)"', MODEL.read_text(encoding="utf-8"))
    assert found is not None, "ReadModels.kt no longer declares SIGNED_IN_PHONE_LABEL"
    assert found.group(1) == SIGNED_IN_PHONE_LABEL
