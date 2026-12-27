"""A key's limits hold for the requests the read walk does not make: reads sent as POST, every
write sent by a read key, and a body that is not JSON.

The routes come from the app itself, so one added later is covered or fails here by name.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.cache.automations import StoredChannel
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.core.ulid import new_ulid
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import declared_scope
from tests.web._fence_seed import FenceSeed, H, build_seed

WRITES = {"POST", "PUT", "PATCH", "DELETE"}
# What each read sent as POST is asked, about the project and record type given.
READ_BODIES: dict[str, dict[str, Any]] = {
    "/api/ui/records/board": {"field": "stage"},
    "/api/v1/records/find": {},
}
# Reads sent as POST that are not about a project's records, each with what covers it.
OTHER_READS = {
    "/api/v1/automations/try": "test_a_key_limited_to_projects_cannot_try_an_automation",
    # Agent messaging is a deliberate channel outside the fence (owner's decision, 2026-12-09).
    "/api/v1/messages/receive": "the caller's own inbox",
    "/api/v1/messages/ack": "the caller's own inbox",
}
# Writes any key may make, since they reach only the caller's own key.
OWN_KEY = {("DELETE", "/api/v1/api-keys/current"), ("PATCH", "/api/v1/api-keys/current")}


@pytest.fixture
def seed(tmp_path: Path) -> Iterator[FenceSeed]:
    yield build_seed(tmp_path)


def _routes(seed: FenceSeed) -> list[tuple[str, str, str | None]]:
    app: Any = seed.owner.app
    return [
        (str(method).upper(), path, declared_scope(info.dependencies or ()))
        for method, path, info in app.iter_routes(include_hidden=True)
        if path.startswith("/api/")
    ]


def _deals(seed: FenceSeed, project_id: str, title: str) -> str:
    kind = RecordTypeDef(
        name="Deal",
        purpose="A sale",
        fields=(
            FieldDef("title", FieldKind.TEXT, required=True),
            FieldDef("stage", FieldKind.ENUM, options=("open", "won")),
        ),
        summary_fields=("title",),
        key_fields=("title",),
        mode="enforce",
    )
    made = seed.owner.post(
        "/api/v1/record-types",
        json={"project_id": project_id, "definition": kind.to_json()},
        headers=H,
    )
    assert made.status_code in (200, 201), made.text
    saved = seed.owner.post(
        "/api/v1/records",
        json={
            "project_id": project_id,
            "type_name": "Deal",
            "values": {"title": title, "stage": "open"},
        },
        headers=H,
    )
    assert saved.status_code in (200, 201), saved.text
    return str(saved.json()["record"]["id"])


def test_every_read_sent_as_post_is_listed(seed: FenceSeed) -> None:
    found = {path for method, path, scope in _routes(seed) if method == "POST" and scope == "read"}
    assert found == set(READ_BODIES) | set(OTHER_READS)


@pytest.mark.parametrize("mode", ["preview", "backtest"])
def test_a_key_limited_to_projects_cannot_try_an_automation(seed: FenceSeed, mode: str) -> None:
    now = "2026-12-26T09:00:00+00:00"
    channel = StoredChannel(
        id=new_ulid(), name="Receiver", preset="generic", method="POST",
        url="https://example.com/hook", headers={}, content_type="application/json",
        body='{"text": {{ message | tojson }}}', sign=False, secret_names=(), enabled=True,
        disabled_reason=None, consecutive_failures=0, last_delivered_at=None,
        created_at=now, updated_at=now,
    )  # fmt: skip
    assert asyncio.run(seed.svc.cache.automations.save_channel(channel, bump=False))
    draft = {
        "events": ["item.created", "item.updated", "comment.created"],
        "message": "{{ item.title }} in {{ item.project }}",
        "channel_id": channel.id,
    }
    body = {**draft, "mode": mode}
    owner = seed.owner.post("/api/v1/automations/try", json=body, headers=H)
    assert owner.status_code == 200 and seed.leaks(owner.text), owner.text
    fenced = seed.fenced.post("/api/v1/automations/try", json=body, headers=H)
    # Server-wide: the route is not there for a key limited to projects.
    assert fenced.status_code == 404 and not seed.leaks(fenced.text), (mode, fenced.text)


@pytest.mark.parametrize("path", sorted(READ_BODIES))
def test_a_read_sent_as_post_stays_inside_the_fence(seed: FenceSeed, path: str) -> None:
    ours, theirs = seed.a.ids["project_id"], seed.b.ids["project_id"]
    _deals(seed, ours, "Alpha deal")
    foreign = _deals(seed, theirs, "BRAVO deal")

    def ask(project_id: str) -> Any:
        return seed.fenced.post(
            path,
            json={**READ_BODIES[path], "project_id": project_id, "type_name": "Deal"},
            headers=H,
        )

    mine = ask(ours)
    assert mine.status_code == 200 and "Alpha deal" in mine.text, (path, mine.text)
    assert not seed.leaks(mine.text) and foreign not in mine.text, path
    missing = new_ulid()
    refused, unknown = ask(theirs), ask(missing)
    assert refused.status_code == unknown.status_code == 404, (path, refused.text)
    assert refused.text.replace(theirs, missing) == unknown.text, path


def test_making_a_key_declares_admin_itself(seed: FenceSeed) -> None:
    # The settings gate refuses other keys first, so a request cannot show a weaker declaration.
    assert ("POST", "/api/v1/api-keys", "admin") in _routes(seed)


def test_a_read_key_makes_no_write(seed: FenceSeed) -> None:
    minted = asyncio.run(ak.mint(seed.svc.cache, label="reader", scope="read"))
    reader = TestClient(seed.owner.app)
    reader._base_headers["Authorization"] = f"Bearer {minted.token}"
    tried, allowed = 0, []
    for method, path, scope in _routes(seed):
        if method not in WRITES or scope == "read" or (method, path) in OWN_KEY:
            continue
        url = re.sub(r"{(\w+)(?::\w+)?}", lambda m: seed.a.ids.get(m.group(1), new_ulid()), path)
        answer = reader.request(method, url, json={}, headers=H)
        tried += 1
        if answer.status_code != 403:
            allowed.append(f"{method} {path}: {answer.status_code} {answer.text[:100]}")
    assert tried > 80
    assert not allowed, "\n".join(allowed)


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("application/x-www-form-urlencoded", b"title=renamed&done=true"),
        ("text/plain", b'{"title": "renamed", "done": true}'),
        (None, b'{"title": "renamed", "done": true}'),
        ("application/json", b'{"title": "renamed", "done": true}'),
    ],
)
def test_an_action_limit_reads_every_body_the_route_would(
    seed: FenceSeed, content_type: str | None, body: bytes
) -> None:
    """A key that may edit but not complete cannot complete by sending the body another way."""
    minted = asyncio.run(
        ak.mint(
            seed.svc.cache,
            label="editor",
            scope="write",
            actions=["update_item", "get_item"],
            known_actions=frozenset({"update_item", "get_item", "complete_item"}),
        )
    )
    editor = TestClient(seed.owner.app)
    editor._base_headers["Authorization"] = f"Bearer {minted.token}"
    url = f"/api/v1/items/{seed.a.ids['item_id']}"
    headers = {**H, **({"Content-Type": content_type} if content_type else {})}
    answer = editor.request("PATCH", url, content=body, headers=headers)
    assert 400 <= answer.status_code < 500, answer.text
    after = seed.owner.get(url, headers=H).json()["item"]
    assert (after["title"], after["done"]) == ("Alpha task", False)
    # The same key may make the edit it is allowed, so the refusal above is the limit's.
    renamed = editor.patch(url, json={"title": "renamed"}, headers=H)
    assert renamed.status_code == 200, renamed.text
