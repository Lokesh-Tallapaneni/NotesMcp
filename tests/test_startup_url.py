"""The address the welcome block tells you to open."""

from __future__ import annotations

import pytest

from notesmcp.startup import open_url


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://127.0.0.1:8765"),
        ("0.0.0.0", "http://127.0.0.1:8765"),
        ("::", "http://127.0.0.1:8765"),
        ("::1", "http://[::1]:8765"),
        ("fe80::1", "http://[fe80::1]:8765"),
        ("[::1]", "http://[::1]:8765"),
        ("notes.local", "http://notes.local:8765"),
    ],
)
def test_open_url(host: str, url: str) -> None:
    assert open_url(host, 8765) == url
