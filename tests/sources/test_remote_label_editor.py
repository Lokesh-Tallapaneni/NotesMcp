"""RemoteLabelEditor: the shared locked read-modify-write behind remote label edits."""

from __future__ import annotations

import asyncio

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.sources._helpers import RemoteLabelEditor


class _Remote:
    def __init__(self, labels: list[str]) -> None:
        self.labels = labels
        self.opened = 0
        self.writes: list[list[str]] = []

    async def ensure_open(self) -> None:
        self.opened += 1

    async def read(self, external_id: str) -> list[str]:
        snapshot = list(self.labels)
        await asyncio.sleep(0)
        return snapshot

    async def write(self, external_id: str, labels: list[str]) -> None:
        self.writes.append(labels)
        self.labels = labels


def _editor(remote: _Remote, **kw: object) -> RemoteLabelEditor:
    return RemoteLabelEditor(
        read=remote.read,
        write=remote.write,
        ensure_open=remote.ensure_open,
        **kw,  # type: ignore[arg-type]
    )


async def test_add_appends_and_strips_whitespace() -> None:
    remote = _Remote(["a"])
    await _editor(remote).add("x", "  b  ")
    assert remote.labels == ["a", "b"] and remote.opened == 1


async def test_add_of_a_present_label_does_not_write() -> None:
    remote = _Remote(["a"])
    await _editor(remote).add("x", "a")
    assert remote.writes == []


async def test_remove_drops_only_the_named_label() -> None:
    remote = _Remote(["a", "b", "c"])
    await _editor(remote).remove("x", "b")
    assert remote.labels == ["a", "c"]


async def test_remove_of_an_absent_label_does_not_write() -> None:
    remote = _Remote(["a"])
    await _editor(remote).remove("x", "zzz")
    assert remote.writes == []


async def test_removing_the_last_label_writes_an_empty_list() -> None:
    remote = _Remote(["a"])
    await _editor(remote).remove("x", "a")
    assert remote.writes == [[]]


@pytest.mark.parametrize("bad", ["", "   ", None])
async def test_blank_labels_are_rejected_before_any_remote_call(bad: str | None) -> None:
    remote = _Remote([])
    editor = _editor(remote)
    for op in (editor.add, editor.remove):
        with pytest.raises(ValidationError, match="must not be empty"):
            await op("x", bad)  # type: ignore[arg-type]
    assert remote.opened == 0 and remote.writes == []


async def test_validator_rejection_stops_the_edit() -> None:
    def no_semicolons(name: str) -> None:
        if ";" in name:
            raise ValidationError(field="label", reason="no ';'")

    remote = _Remote(["a"])
    editor = _editor(remote, validate=no_semicolons)
    with pytest.raises(ValidationError, match="no ';'"):
        await editor.add("x", "a;b")
    assert remote.opened == 0 and remote.labels == ["a"]


async def test_concurrent_adds_do_not_lose_a_label() -> None:
    remote = _Remote([])
    editor = _editor(remote)
    await asyncio.gather(*(editor.add("x", f"t{n}") for n in range(8)))
    assert sorted(remote.labels) == sorted(f"t{n}" for n in range(8))
