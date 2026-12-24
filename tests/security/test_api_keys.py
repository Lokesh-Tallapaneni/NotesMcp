"""API key mint, verify, revoke, list — table-level coverage."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.security import api_keys as ak
from tests.databases import make_cache


async def _open(tmp_path: Path) -> UnifiedCache:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    return cache


@pytest.mark.asyncio
async def test_mint_returns_one_shot_secret(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        minted = await ak.mint(cache, label="claude-desktop")
        # Token is formatted nmcp_<prefix>.<secret>; secret is the only
        # part the caller ever sees in plaintext.
        assert minted.token.startswith("nmcp_")
        assert minted.label == "claude-desktop"
        assert len(minted.prefix) == 8
        assert minted.secret
        # The hash on disk is NOT the plaintext.
        async with (
            cache.connect() as conn,
            conn.execute(
                "SELECT secret_sha256 FROM api_keys WHERE prefix=?", (minted.prefix,)
            ) as cur,
        ):
            row = await cur.fetchone()
        assert row is not None
        assert minted.secret.encode("utf-8") != bytes(row[0])
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_mint_rejects_empty_label(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        with pytest.raises(ValidationError):
            await ak.mint(cache, label="   ")
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_verify_accepts_freshly_minted_token(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        minted = await ak.mint(cache, label="x")
        key = await ak.verify(cache, token=minted.token)
        assert key is not None
        assert key.prefix == minted.prefix
        assert key.last_used_at is not None
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_verify_accepts_bearer_prefix(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        minted = await ak.mint(cache, label="x")
        key = await ak.verify(cache, token=f"Bearer {minted.token}")
        assert key is not None
        assert key.prefix == minted.prefix
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_verify_rejects_garbage(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await ak.mint(cache, label="x")
        assert await ak.verify(cache, token="") is None
        assert await ak.verify(cache, token="not-a-token") is None
        assert await ak.verify(cache, token="nmcp_") is None
        assert await ak.verify(cache, token="nmcp_short_") is None
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_verify_rejects_wrong_secret_at_existing_prefix(tmp_path: Path) -> None:
    """The critical constant-time-compare path: token parses cleanly, prefix
    matches a real row, but the secret is wrong. Must reach hmac.compare_digest
    and fail there — not bail earlier on a parse error.
    """
    cache = await _open(tmp_path)
    try:
        minted = await ak.mint(cache, label="x")
        # Same prefix, attacker-guessed secret. Use the real "." separator so
        # parse_token succeeds and the verify path actually hits the hash
        # comparison.
        tampered = f"nmcp_{minted.prefix}.{'a' * 40}"
        # Parser must accept the token's structure — this is the assertion
        # that distinguishes "rejected on parse" (insecure regression) from
        # "rejected on hash mismatch" (the path we're guarding).
        assert ak.parse_token(tampered) == (minted.prefix, "a" * 40)
        assert await ak.verify(cache, token=tampered) is None
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_revoked_key_no_longer_verifies(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        minted = await ak.mint(cache, label="x")
        assert await ak.verify(cache, token=minted.token) is not None
        revoked = await ak.revoke(cache, prefix=minted.prefix)
        assert revoked is True
        assert await ak.verify(cache, token=minted.token) is None
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_revoke_unknown_prefix_is_noop(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        ok = await ak.revoke(cache, prefix="nonexistent")
        assert ok is False
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_list_keys_orders_active_before_revoked(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        await ak.mint(cache, label="a")
        b = await ak.mint(cache, label="b")
        await ak.mint(cache, label="c")
        await ak.revoke(cache, prefix=b.prefix)
        keys = await ak.list_keys(cache)
        active = [k for k in keys if k.revoked_at is None]
        revoked = [k for k in keys if k.revoked_at is not None]
        assert {k.label for k in active} == {"a", "c"}
        assert {k.label for k in revoked} == {"b"}
        # Active ones must come first in the list (UI ordering invariant).
        first_active_idx = keys.index(active[0])
        last_revoked_idx = keys.index(revoked[-1])
        assert first_active_idx < last_revoked_idx
    finally:
        await cache.close()


@pytest.mark.asyncio
async def test_has_any_active_key_reports_correctly(tmp_path: Path) -> None:
    cache = await _open(tmp_path)
    try:
        assert await ak.has_any_active_key(cache) is False
        minted = await ak.mint(cache, label="x")
        assert await ak.has_any_active_key(cache) is True
        await ak.revoke(cache, prefix=minted.prefix)
        assert await ak.has_any_active_key(cache) is False
    finally:
        await cache.close()


def test_parse_token_handles_edge_cases() -> None:
    """Direct unit coverage for the wire-format parser."""
    assert ak.parse_token("") is None
    assert ak.parse_token("nmcp_") is None
    assert ak.parse_token("nmcp_abc12345.") is None  # secret half empty
    assert ak.parse_token("nmcp_.xyz") is None  # prefix half empty
    assert ak.parse_token("Bearer nmcp_abc12345.xyz") == ("abc12345", "xyz")
    assert ak.parse_token("nmcp_abc12345.xyz") == ("abc12345", "xyz")
    assert ak.parse_token("bearer nmcp_abc12345.xyz") == ("abc12345", "xyz")  # case-insensitive
    # A secret containing underscores must round-trip — that was the previous
    # bug. The dot separator is unambiguous because urlsafe-base64 secrets
    # never contain it.
    assert ak.parse_token("nmcp_abc12345.x_y_z") == ("abc12345", "x_y_z")


async def test_a_key_revoked_at_the_replacement_never_writes_through_the_old_server(
    postgres_container: object,
) -> None:
    """The old server's cached verification may be stale after a handover; it never takes the
    database back, so that key gets no write there (it asks to be restarted instead)."""
    import asyncio

    from notesmcp.core.errors import DatabaseBusyError
    from notesmcp.storage.url import parse_database_url
    from tests.databases import fresh_postgres_dsn

    dsn = await fresh_postgres_dsn(postgres_container)
    old = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
    await old.open()
    try:
        await old.migrate()
        minted = await ak.mint(old, label="x", scope="write")
        assert await ak.verify(old, token=minted.token) is not None  # now cached on the old one
        new = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
        await asyncio.wait_for(new.open(), 20)
        try:
            assert await ak.revoke(new, prefix=minted.prefix)
        finally:
            await new.close()  # the new version failed
        await asyncio.wait_for(old.wait_until_abandoned(), 15)
        with pytest.raises(DatabaseBusyError, match="handing over"):
            await old.set_app_setting("probe", "1")
        assert await ak.verify(old, token=minted.token) is None  # read fresh: revoked
    finally:
        await old.close()


async def test_a_handed_over_server_reads_every_key_fresh_from_the_database(
    postgres_container: object,
) -> None:
    """After a successful handover the old server can still be reached for a moment; a check it
    cached would keep a key the replacement revoked working for reads there (CodeRabbit)."""
    import asyncio

    from notesmcp.storage.url import parse_database_url
    from tests.databases import fresh_postgres_dsn

    dsn = await fresh_postgres_dsn(postgres_container)
    old = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
    await old.open()
    try:
        await old.migrate()
        minted = await ak.mint(old, label="x", scope="write")
        new = UnifiedCache.open_url(parse_database_url(dsn), handoff_wait_s=20)
        await asyncio.wait_for(new.open(), 20)
        try:
            assert (
                await ak.verify(old, token=minted.token) is not None
            )  # checked after the handover
            assert await ak.revoke(new, prefix=minted.prefix)
            assert await ak.verify(old, token=minted.token) is None
        finally:
            await new.close()
    finally:
        await old.close()
