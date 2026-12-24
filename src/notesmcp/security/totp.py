"""Authenticator-app codes (TOTP, RFC 6238): six digits that change every 30 seconds."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import unicodedata
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
# A code from the step before or after is accepted too, for a phone clock a little off.
DRIFT_STEPS = 1
_SECRET_BYTES = 20


def new_secret() -> str:
    """A random secret in the base32 form authenticator apps take, without padding."""
    return base64.b32encode(secrets.token_bytes(_SECRET_BYTES)).decode("ascii").rstrip("=")


def step_at(unix_time: float) -> int:
    return int(unix_time // STEP_SECONDS)


def code_for(secret: str, step: int) -> str:
    """The code an authenticator shows for ``secret`` during ``step``."""
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def matching_step(secret: str, code: str, unix_time: float, *, after: int = -1) -> int | None:
    """The step ``code`` belongs to, near ``unix_time`` and later than ``after``, or None.

    ``after`` is the last step already used, so a code seen once is refused if seen again.
    """
    typed = "".join(code.split())
    if len(typed) != DIGITS or not typed.isdecimal():
        return None
    # A keyboard may type the digits in another script (Arabic-Indic, full width); they are the
    # same code, and compare_digest takes only ASCII text.
    typed = "".join(str(unicodedata.decimal(c)) for c in typed)
    now = step_at(unix_time)
    for step in range(now - DRIFT_STEPS, now + DRIFT_STEPS + 1):
        if step > after and hmac.compare_digest(code_for(secret, step), typed):
            return step
    return None


def setup_uri(secret: str, *, account: str, issuer: str = "NotesMCP") -> str:
    """The ``otpauth://`` address an authenticator app reads from a QR code."""
    label = quote(f"{issuer}:{account}")
    query = urlencode(
        {"secret": secret, "issuer": issuer, "digits": DIGITS, "period": STEP_SECONDS}
    )
    return f"otpauth://totp/{label}?{query}"


__all__ = ["DIGITS", "STEP_SECONDS", "code_for", "matching_step", "new_secret", "setup_uri"]
