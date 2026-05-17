import pytest

from notesmcp.core.errors import ConflictError, NotFoundError
from notesmcp.mcp_server.ids import resolve_item_id


def test_full_ulid_pass_through() -> None:
    full = "01HXYZABCDEFGHIJKLMNOPQRST"
    assert resolve_item_id(full, candidates=[full]) == full


def test_short_prefix_unique() -> None:
    a = "01ABCDEFGHIJKLMNOPQRSTUVWX"
    b = "01ZYXWVUTSRQPONMLKJIHGFEDC"
    assert resolve_item_id("01ABCD", candidates=[a, b]) == a


def test_short_prefix_ambiguous_raises_conflict() -> None:
    a = "01ABCDEFGHIJKLMNOPQRSTUVWX"
    b = "01ABCDZZZZZZZZZZZZZZZZZZZZ"
    with pytest.raises(ConflictError) as ctx:
        resolve_item_id("01ABCD", candidates=[a, b])
    assert "01ABCD" in str(ctx.value)


def test_unknown_prefix_raises_not_found() -> None:
    with pytest.raises(NotFoundError):
        resolve_item_id("01ZZZZ", candidates=["01ABCDEFGHIJKLMNOPQRSTUVWX"])


def test_short_prefix_too_short() -> None:
    with pytest.raises(NotFoundError):
        resolve_item_id("01A", candidates=["01ABCDEFGHIJKLMNOPQRSTUVWX"])
