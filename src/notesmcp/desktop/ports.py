"""Finding a port the desktop app can listen on."""

from __future__ import annotations

import socket


def is_free(host: str, port: int) -> bool:
    """Nothing listens on ``port`` (a bind succeeds)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def next_free_port(host: str, start: int, *, tries: int = 50) -> int:
    """``start`` when nothing listens on it, else the first free port after it."""
    for port in range(start, min(start + tries, 65536)):
        if is_free(host, port):
            return port
    raise OSError(f"no free port between {start} and {start + tries - 1} on {host}")


__all__ = ["is_free", "next_free_port"]
