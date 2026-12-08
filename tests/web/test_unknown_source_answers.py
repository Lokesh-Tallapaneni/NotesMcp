"""An unknown source name is one error everywhere: 404 unknown_source (D32, D-B9).

The Settings routes, which need a session, are checked in test_settings_source_credentials.py.
"""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/sources/nosuch"),
        ("POST", "/webhooks/nosuch"),
    ],
)
def test_an_unknown_source_is_unknown_source_on_every_route(
    client: TestClient,  # noqa: F811
    method: str,
    path: str,
) -> None:
    answer = client.request(method, path, json={"values": {}}, headers=H)
    assert answer.status_code == 404, answer.text
    assert answer.json()["code"] == "unknown_source", answer.text
