"""Storing an attachment never leaves a file the database does not know about."""

from __future__ import annotations

import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from notesmcp.core.clock import utc_now
from notesmcp.core.errors import NotFoundError
from notesmcp.services import attachments

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class _Boom(Exception):
    pass


def _agg(folder: Path, *, add_fails: bool = False, row: dict[str, Any] | None = None) -> Any:
    async def add_attachment(**kwargs: Any) -> None:
        if add_fails:
            raise _Boom("insert failed")

    async def get_attachment(attachment_id: str) -> dict[str, Any] | None:
        return row

    return SimpleNamespace(
        settings=SimpleNamespace(attachments_path=folder),
        cache=SimpleNamespace(add_attachment=add_attachment, get_attachment=get_attachment),
        clock=utc_now,
    )


@pytest.fixture(autouse=True)
def _any_item_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    async def require_item(agg: Any, item_id: str, access: str = "read") -> None:
        return None

    monkeypatch.setattr(attachments, "require_item", require_item)


async def _store(agg: Any) -> dict[str, Any]:
    return await attachments.store(
        agg,
        "item-1",
        file_name="a.png",
        content_base64=base64.b64encode(PNG).decode(),
        added_by="test",
    )


async def test_a_failed_insert_removes_the_written_file(tmp_path: Path) -> None:
    folder = tmp_path / "files"
    with pytest.raises(_Boom):
        await _store(_agg(folder, add_fails=True))
    assert list(folder.iterdir()) == []


async def test_a_failed_write_leaves_no_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "files"

    def half_write(self: Path, data: bytes) -> int:
        with self.open("wb") as fh:
            fh.write(data[:4])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", half_write)
    with pytest.raises(OSError, match="disk full"):
        await _store(_agg(folder))
    assert list(folder.iterdir()) == []


async def test_a_stored_file_is_kept(tmp_path: Path) -> None:
    folder = tmp_path / "files"
    row = {
        "id": "x",
        "item_id": "item-1",
        "file_name": "a.png",
        "mime_type": "image/png",
        "size_bytes": len(PNG),
        "source": "local",
        "upstream_url": None,
        "added_by": "test",
        "created_at": "now",
    }
    await _store(_agg(folder, row=row))
    assert [p.read_bytes() for p in folder.iterdir()] == [PNG]


async def test_reading_an_attachment_checks_the_items_fence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """read() goes through require_item, so a caller that cannot reach the attachment's item (a
    fenced key, an unfenced aggregator) is refused before any bytes are read — not left to the
    fenced cache alone."""
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "att-1").write_bytes(PNG)
    row = {"attachment_id": "att-1", "item_id": "item-9", "stored_name": "att-1"}

    async def deny(agg: Any, item_id: str, access: str = "read") -> None:
        raise NotFoundError(f"item not found: {item_id}")

    monkeypatch.setattr(attachments, "require_item", deny)
    with pytest.raises(NotFoundError):
        await attachments.read(_agg(folder, row=row), "att-1")
