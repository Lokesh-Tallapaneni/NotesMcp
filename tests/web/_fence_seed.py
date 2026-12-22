"""Two projects for the fenced-key tests: A (with sub-project Web) is the key's, B is not.

Everything is written through the real routes by the owner, so B has items, records, tags, people,
links, a dependency into A, an attachment, a pin and a saved view, each carrying a marker string a
fenced response must never contain.
"""

from __future__ import annotations

import asyncio
import base64
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.security import api_keys as ak
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
# Words only B's data (and the Inbox) carries; a fenced response holding one leaked it.
WORDS = ("Bravo", "BRAVO", "bravotag", "Bravoperson", "INBOXSECRET")


def _kind(name: str) -> RecordTypeDef:
    return RecordTypeDef(
        name=name,
        purpose="A thing to track",
        fields=(FieldDef("title", FieldKind.TEXT, required=True),),
        summary_fields=("title",),
        key_fields=("title",),
        mode="enforce",
    )


@dataclass
class Side:
    """The ids of one project's seeded data, keyed by the route path parameter they fill."""

    ids: dict[str, str] = field(default_factory=dict)


@dataclass
class FenceSeed:
    svc: AggregatorService
    owner: TestClient
    fenced: TestClient
    token: str
    a: Side
    b: Side

    @property
    def markers(self) -> set[str]:
        return {*WORDS, *(v for k, v in self.b.ids.items() if len(v) > 8 and k != "link_type")}

    def leaks(self, text: str) -> list[str]:
        return sorted(m for m in self.markers if m in text)


def _post(c: TestClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    r = c.post(path, json=body, headers=H)
    assert r.status_code in (200, 201), (path, r.status_code, r.text)
    return dict(r.json())


def _side(c: TestClient, name: str, project_id: str, word: str) -> Side:
    s = Side()
    p = project_id
    task = _post(c, "/api/v1/items", {"title": f"{word} task", "project_id": p, "is_task": True})
    note = _post(
        c,
        "/api/v1/items",
        {"title": f"{word} note", "project_id": p, "tags": [f"{word.lower()}tag"]},
    )
    s.ids.update(
        item_id=task["id"],
        from_item_id=task["id"],
        to_item_id=note["id"],
        blocker_id=task["id"],
        blocked_id=note["id"],
        project_id=p,
        link_type="related_to",
    )
    _post(
        c,
        "/api/v1/links",
        {"from_item_id": task["id"], "to_item_id": note["id"], "link_type": "related_to"},
    )
    att = _post(
        c,
        f"/api/v1/items/{note['id']}/attachments",
        {"file_name": f"{word}.png", "content_base64": base64.b64encode(PNG).decode()},
    )
    s.ids["attachment_id"] = att["id"]
    person = _post(c, f"/api/v1/projects/{p}/people", {"name": f"{word}person"})
    s.ids["person_id"] = str(person.get("id") or person.get("person_id"))
    kind = _post(
        c, "/api/v1/record-types", {"project_id": p, "definition": _kind(f"{word}Kind").to_json()}
    )
    s.ids.update(type_name=f"{word}Kind", type_id=str(kind.get("id") or kind["type"]["id"]))
    rec = _post(
        c,
        "/api/v1/records",
        {"project_id": p, "type_name": f"{word}Kind", "values": {"title": f"{word} record"}},
    )
    s.ids["record_id"] = rec["record"]["id"]
    tags = c.get("/api/v1/tags", headers=H).json()
    tag = next(t for t in tags.get("items", tags) if t["name"] == f"{word.lower()}tag")
    s.ids["tag_id"] = tag["id"]
    _post(c, f"/api/v1/projects/{p}/updates", {"body": f"{word} update"})
    return s


def build_seed(tmp_path: Path) -> FenceSeed:
    svc = asyncio.run(_build_aggregator())
    svc.settings.attachments_path = tmp_path / "files"
    app = create_app(service=svc)
    owner = TestClient(app)
    acme = _post(owner, "/api/v1/projects", {"name": "Alpha"})["id"]
    web = _post(owner, "/api/v1/projects", {"name": "Web", "parent_id": acme})["id"]
    bravo = _post(owner, "/api/v1/projects", {"name": "Bravo"})["id"]
    a = _side(owner, "Alpha", acme, "Alpha")
    b = _side(owner, "Bravo", bravo, "BRAVO")
    _post(owner, "/api/v1/items", {"title": "web child task", "project_id": web, "is_task": True})
    _post(owner, "/api/v1/items", {"title": "INBOXSECRET thought"})
    # Across the fence: A's task waits on B's task, and A's note links to B's note.
    _post(
        owner,
        "/api/v1/links",
        {"from_item_id": b.ids["item_id"], "to_item_id": a.ids["item_id"], "link_type": "blocks"},
    )
    _post(
        owner,
        "/api/v1/links",
        {
            "from_item_id": a.ids["to_item_id"],
            "to_item_id": b.ids["to_item_id"],
            "link_type": "related_to",
        },
    )
    owner.patch(f"/api/v1/items/{b.ids['item_id']}", json={"pinned": True}, headers=H)
    _post(
        owner,
        "/api/v1/saved-views",
        {"scope": "tasks", "name": "BRAVO view", "state": {"tab": "all", "q": "BRAVO"}},
    )
    minted = asyncio.run(ak.mint(svc.cache, label="alpha-bot", projects=[(acme, "write")]))
    fenced = TestClient(app)
    fenced._base_headers["Authorization"] = f"Bearer {minted.token}"
    return FenceSeed(svc=svc, owner=owner, fenced=fenced, token=minted.token, a=a, b=b)


def fill(path: str, ids: dict[str, str]) -> str | None:
    """``path`` with each ``{param}`` filled from ``ids``; None when a parameter has no value."""
    missing = [p for p in re.findall(r"{(\w+)}", path) if p not in ids]
    if missing:
        return None
    return re.sub(r"{(\w+)}", lambda m: ids[m.group(1)], path)
