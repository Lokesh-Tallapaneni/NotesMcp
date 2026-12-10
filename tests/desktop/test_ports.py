"""The desktop app moves to the next free port when the usual one is taken."""

from __future__ import annotations

import socket

from notesmcp.desktop.ports import next_free_port


def test_a_free_port_is_kept() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
    assert next_free_port("127.0.0.1", free) == free


def test_a_taken_port_moves_to_the_next_free_one() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        chosen = next_free_port("127.0.0.1", port)
    assert chosen != port and port < chosen <= port + 50
