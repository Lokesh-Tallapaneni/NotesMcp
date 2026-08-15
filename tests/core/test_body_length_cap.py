"""Body-length cap on add_item + set_body — bounded probes only.

Uses in-process ItemService against a FakeAdapter; no HTTP, no big I/O.
Probes at the boundary (MAX_BODY_LEN and MAX_BODY_LEN + 1) so the test
proves the cap without ever allocating an unbounded string.
"""

from __future__ import annotations

import asyncio

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.core.models import MAX_BODY_LEN, validate_body
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


def test_validate_body_accepts_at_the_cap() -> None:
    """Exactly MAX_BODY_LEN bytes → allowed. Bounded probe."""
    at_cap = "x" * MAX_BODY_LEN
    assert validate_body(at_cap) == at_cap


def test_validate_body_rejects_one_over_cap() -> None:
    """One byte over the cap → ValidationError. Bounded probe."""
    over = "x" * (MAX_BODY_LEN + 1)
    with pytest.raises(ValidationError) as ei:
        validate_body(over)
    assert "must be <=" in str(ei.value)


def test_validate_body_none_coerces_to_empty() -> None:
    assert validate_body(None) == ""


def test_add_item_rejects_oversize_body() -> None:
    """End-to-end via ItemService: oversize body raises before touching adapter."""
    svc = ItemService(adapter=FakeAdapter())
    over = "x" * (MAX_BODY_LEN + 1)
    with pytest.raises(ValidationError):
        asyncio.run(svc.add_item(title="t", body=over))


def test_set_body_rejects_oversize_body() -> None:
    """set_body carries the same cap so the second write path can't bypass it."""
    svc = ItemService(adapter=FakeAdapter())
    item = asyncio.run(svc.add_item(title="ok", body="short"))
    with pytest.raises(ValidationError):
        asyncio.run(svc.set_body(item.id, "x" * (MAX_BODY_LEN + 1)))


def test_body_cap_measured_in_utf8_bytes() -> None:
    """N-009: multi-byte characters must count at their encoded size."""
    import pytest

    from notesmcp.core.errors import ValidationError
    from notesmcp.core.models import MAX_BODY_LEN, validate_body

    three_byte_char = "\u0c05"  # Telugu letter A: 3 bytes in UTF-8
    over = three_byte_char * (MAX_BODY_LEN // 3 + 1)
    assert len(over) < MAX_BODY_LEN  # char count under, byte count over
    with pytest.raises(ValidationError):
        validate_body(over)
    assert validate_body("x" * MAX_BODY_LEN) == "x" * MAX_BODY_LEN
