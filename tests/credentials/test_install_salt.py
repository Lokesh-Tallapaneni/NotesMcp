"""Credentials are encrypted under a per-install salt at OWASP's PBKDF2 cost (SEC-005).

The salt used to be one constant for every install, which lets one precomputation serve all of
them when a master key is human-chosen. Each install now draws its own; older rows still read
and are rewritten in the current format when the master key is rotated.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from notesmcp.cache.unified import UnifiedCache
from notesmcp.credentials import crypto
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _rows(cache: UnifiedCache) -> dict[str, bytes]:
    async with (
        cache.connect() as conn,
        conn.execute("SELECT source, value_encrypted FROM credentials") as cur,
    ):
        return {str(r[0]): bytes(r[1]) for r in await cur.fetchall()}


def test_the_pbkdf2_cost_meets_owasp() -> None:
    assert crypto._ITERATIONS >= 600_000


def test_two_installs_draw_different_salts() -> None:
    a, b = crypto.encrypt("x", master_key="k"), crypto.encrypt("x", master_key="k")
    assert a[1 : 1 + crypto.SALT_BYTES] != b[1 : 1 + crypto.SALT_BYTES]


async def test_every_row_of_one_install_shares_its_salt(cache: UnifiedCache) -> None:
    store = CredentialStore(cache=cache, master_key="mk")
    await store.set("github", "token", "one")
    await store.set("notion", "token", "two")
    salts = {ct[1 : 1 + crypto.SALT_BYTES] for ct in (await _rows(cache)).values()}
    assert len(salts) == 1
    again = CredentialStore(cache=cache, master_key="mk")
    await again.set("todoist", "token", "three")
    assert len({ct[1 : 1 + crypto.SALT_BYTES] for ct in (await _rows(cache)).values()}) == 1


async def test_a_row_saved_before_the_salt_still_reads(cache: UnifiedCache) -> None:
    v1 = b"\x01" + Fernet(crypto.derive_key("mk")).encrypt(b"ghp_old")
    async with cache.connect() as conn:
        await conn.execute(
            "INSERT INTO credentials (source, key, value_encrypted, updated_at) "
            "VALUES ('github', 'token', ?, 'x')",
            (v1,),
        )
    assert await CredentialStore(cache=cache, master_key="mk").get("github", "token") == "ghp_old"


async def test_rotation_rewrites_legacy_rows_under_a_fresh_salt(cache: UnifiedCache) -> None:
    store = CredentialStore(cache=cache, master_key="old")
    await store.set("notion", "token", "new-format")
    before = (await _rows(cache))["notion"][1 : 1 + crypto.SALT_BYTES]
    async with cache.connect() as conn:
        await conn.execute(
            "INSERT INTO credentials (source, key, value_encrypted, updated_at) "
            "VALUES ('github', 'token', ?, 'x')",
            (b"\x01" + Fernet(crypto.derive_key("old")).encrypt(b"ghp_old"),),
        )
    assert await store.rotate_master_key(new_key="new") == 2
    rows = await _rows(cache)
    assert {ct[:1] for ct in rows.values()} == {b"\x02"}
    salts = {ct[1 : 1 + crypto.SALT_BYTES] for ct in rows.values()}
    assert len(salts) == 1 and before not in salts
    restarted = CredentialStore(cache=cache, master_key="new")
    assert await restarted.get("github", "token") == "ghp_old"
    assert await restarted.get("notion", "token") == "new-format"
