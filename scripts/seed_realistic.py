# ruff: noqa: RUF001
"""Seed a running NotesMCP web server with realistic, deterministic data for UI audits.

Usage:
    uv run python scripts/seed_realistic.py --base-url http://127.0.0.1:8781 --items 2000

Talks to the HTTP API from loopback (the API-key gate is bypassed there), so point it only at a
throwaway server started with its own ``NOTESMCP_SQLITE_PATH``. The same ``--seed`` gives the same
titles, bodies, tags, due spread, hierarchy and dependencies. Content imitates an engineering team:
ticket ids, a four-level project tree, markdown runbooks (tables, code, links, images, footnotes),
raw HTML and hostile snippets for sanitiser checks, and attachments of several types made on the fly.
"""

from __future__ import annotations

import argparse
import base64
import io
import random
import sys
import time
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from _sample_files import SPEC_PAGES, jpeg_rotated, pdf, png

from notesmcp.core.limits import MAX_BODY_BYTES

TEAMS = ["Payments", "Platform", "Mobile", "Data", "Security", "Growth"]
AREAS = ["API", "Billing", "Checkout", "Auth", "Search", "Ingest", "Release", "Observability"]
VERBS = ["Fix", "Add", "Migrate", "Investigate", "Remove", "Document", "Harden", "Speed up"]
OBJECTS = [
    "retry on 502 from the card gateway",
    "idempotency keys for refunds",
    "flaky login test on CI",
    "p99 latency on /search",
    "legacy cron that rotates tokens",
    "dashboard for ingest lag",
    "pagination on the export endpoint",
    "memory leak in the worker pool",
    "dark mode contrast on settings",
    "rate limit for public webhooks",
]
TAGS = ["backend", "frontend", "infra", "bug", "tech-debt", "customer", "security", "perf", "docs"]
PRIORITIES = [None, None, "low", "medium", "high", "urgent"]

RUNBOOK = """# Incident runbook: {area}

Owner: {team} on-call. Escalate after **15 minutes** without progress.

## Checks

| Step | Command | Expected |
|---|---|---|
| 1 | `kubectl get pods -n {slug}` | all `Running` |
| 2 | `curl -s https://status.example.com/api` | `{{"ok": true}}` |
| 3 | Grafana board | error rate < 1% |

## Restart

```bash
kubectl rollout restart deploy/{slug}-api -n {slug}
kubectl rollout status deploy/{slug}-api -n {slug} --timeout=120s
```

```python
def backoff(attempt: int) -> float:
    return min(30.0, 0.5 * 2 ** attempt)
```

1. Page the owner
   - Primary: see the rota
     - Backup: team lead
       - Last resort: [[Platform handbook]]
2. Post in the incident channel
   * [ ] status page updated
   * [x] customer support told

> Never restart the database primary during business hours.
> Ask the DBA first.

Links: https://example.com/runbooks/{slug}, [dashboard](https://grafana.example.com/d/{slug}),
<mailto:oncall@example.com>, [call the bridge](tel:+15550100), and a very long one
https://example.com/a/very/long/path/that/keeps/going/and/going/without/any/break/{slug}/0123456789abcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnopqrstuvwxyz

![architecture diagram](https://placehold.co/600x200.png)

Footnote reference[^1] and a hard break at the end of this line\\
next line.

[^1]: The footnote text.

Mixed scripts: مرحبا بالعالم · 你好，世界 · 🚀✅🔥
"""

HOSTILE = """# Sanitiser probes

<script>window.__pwned = 1</script>
<img src=x onerror="window.__pwned = 2">
<iframe src="https://example.com"></iframe>
<style>body { display: none }</style>
<svg><script>window.__pwned = 3</script></svg>
<a href="javascript:window.__pwned=4">raw html js link</a>

[md js link](javascript:window.__pwned=5)
[md data link](data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==)
[md vbscript](vbscript:msgbox(1))
[spaced js](java%0Ascript:window.__pwned=6)
![img js](javascript:window.__pwned=7)
![img data svg](data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9YWxlcnQoMSk+)
[text says example.com](https://evil.example.net/login)
[[<img src=x onerror=window.__pwned=8>]]
"""


def _zip(files: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return out.getvalue()


def attachment_set(rng: random.Random) -> list[tuple[str, bytes]]:
    """One of each file type the viewer has to handle, built in memory."""
    return [
        ("screenshot.png", png(320, 200, (40, 90, 160))),
        ("large-diagram.png", png(3000, 2000, (200, 120, 40))),
        ("photo.jpg", jpeg_rotated()),  # real JPEG, EXIF says "turn 90 degrees clockwise"
        ("spec.pdf", pdf(SPEC_PAGES)),  # three pages of real text
        ("notes.txt", b"Plain text notes.\nSecond line.\n" * 20),
        ("README.md", b"# Readme\n\n- one\n- two\n\n```js\nconsole.log(1)\n```\n"),
        ("export.csv", b"id,title,status\nPAY-1,Fix retry,open\nPAY-2,Add keys,done\n"),
        ("config.json", b'{"retries": 3, "backoff": "exponential"}'),
        ("page.html", b"<h1>Hello</h1><script>alert(1)</script>"),
        ("icon.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'),
        ("bundle.zip", _zip({"a.txt": "a", "b/c.txt": "c"})),
        ("report.docx", _zip({"[Content_Types].xml": "<Types/>", "word/document.xml": "<w/>"})),
        ("screenshot.png", png(64, 64, (10, 160, 90))),
    ]


class Seeder:
    def __init__(self, client: httpx.Client, rng: random.Random) -> None:
        self.client = client
        self.rng = rng
        self.task_ids: set[str] = set()

    def send(self, path: str, payload: dict[str, Any], method: str = "POST") -> httpx.Response:
        """Send, waiting out the server's per-minute budget (429) instead of failing."""
        while True:
            response = self.client.request(method, path, json=payload)
            if response.status_code != 429:
                return response
            time.sleep(float(response.json().get("details", {}).get("retry_after", 2)))

    def existing_items(self) -> int:
        """How many items the server already holds; the seed is for an empty, throwaway server."""
        response = self.send("/api/v1/queries/stats", {}, "GET")
        response.raise_for_status()
        return int(response.json()["total"])

    def post(self, path: str, payload: dict[str, Any], method: str = "POST") -> dict[str, Any]:
        response = self.send(path, payload, method)
        if response.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {response.status_code}: {response.text[:300]}")
        data: dict[str, Any] = response.json()
        return data

    def projects(self) -> list[str]:
        """A four-level tree: team / area / epic / milestone."""
        ids: list[str] = []
        for team in TEAMS:
            team_id = self.post("/api/v1/projects", {"name": team})["id"]
            ids.append(team_id)
            for area in self.rng.sample(AREAS, 3):
                area_id = self.post(
                    "/api/v1/projects",
                    {"name": f"{team} {area}", "parent_id": team_id},
                )["id"]
                ids.append(area_id)
                epic_name = f"{area} reliability Q{self.rng.randint(1, 4)}"
                epic_id = self.post(
                    "/api/v1/projects",
                    {"name": epic_name, "parent_id": area_id},
                )["id"]
                ids.append(epic_id)
                ids.append(
                    self.post(
                        "/api/v1/projects",
                        {
                            "name": f"Milestone {self.rng.randint(1, 9)}",
                            "parent_id": epic_id,
                        },
                    )["id"]
                )
        return ids

    def items(self, count: int, project_ids: list[str]) -> list[str]:
        now = datetime.now(UTC)
        ids: list[str] = []
        for index in range(count):
            team = self.rng.choice(TEAMS)
            key = f"{team[:3].upper()}-{1000 + index}"
            is_task = self.rng.random() < 0.8
            title = f"{key} {self.rng.choice(VERBS)} {self.rng.choice(OBJECTS)}"
            if index % 97 == 0:
                title += " " + " ".join(["with a very long title that keeps going"] * 6)
            if index % 53 == 0:
                title = f"[{key}](https://tracker.example.com/{key}) {title}"
            body = ""
            if index % 25 == 0:
                body = RUNBOOK.format(area=self.rng.choice(AREAS), team=team, slug=team.lower())
            elif self.rng.random() < 0.5:
                body = f"See https://tracker.example.com/{key} for context. Related: [[{key}]]."
            due = None
            if is_task and self.rng.random() < 0.6:
                due = (now + timedelta(days=self.rng.randint(-20, 40))).date().isoformat()
            payload: dict[str, Any] = {
                "title": title[:200],
                "body": body,
                "is_task": is_task,
                "tags": self.rng.sample(TAGS, self.rng.randint(0, 4)),
                "project_id": self.rng.choice(project_ids) if self.rng.random() < 0.85 else None,
                "due": due,
                "priority": self.rng.choice(PRIORITIES),
            }
            made = self.post("/api/v1/items", payload)["id"]
            ids.append(made)
            if is_task:
                self.task_ids.add(made)
        return ids

    def hierarchy_and_deps(self, ids: list[str]) -> None:
        """Parent chains up to four deep and a dependency web (acyclic: blockers come first)."""
        for index in range(1, len(ids), 4):
            parent = ids[index - 1]
            self.post(f"/api/v1/items/{ids[index]}", {"parent_id": parent}, "PATCH")
            if index + 1 < len(ids) and index % 8 == 1:
                self.post(f"/api/v1/items/{ids[index + 1]}", {"parent_id": ids[index]}, "PATCH")
        for index in range(len(ids) // 3):
            blocked = self.rng.randrange(1, len(ids))
            blocker = self.rng.randrange(0, blocked)
            if ids[blocker] not in self.task_ids:
                continue  # a note can never be done, so the server refuses it as a blocker
            response = self.send(
                "/api/v1/links",
                {"from_item_id": ids[blocker], "to_item_id": ids[blocked], "link_type": "blocks"},
            )
            if response.status_code >= 400 and response.status_code != 409:
                print(f"dependency {index}: {response.status_code} {response.text[:120]}")

    def specials(self, project_ids: list[str]) -> list[str]:
        """Hand-written items for rendering and safety checks."""
        made = [
            self.post(
                "/api/v1/items",
                {
                    "title": "Platform handbook",
                    "body": RUNBOOK.format(area="API", team="Platform", slug="platform"),
                },
            )["id"],
            self.post("/api/v1/items", {"title": "Sanitiser probes", "body": HOSTILE})["id"],
            self.post(
                "/api/v1/items",
                {
                    "title": "Huge note (at the body limit)",
                    "body": ("Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 9000)[
                        :MAX_BODY_BYTES
                    ],
                },
            )["id"],
            self.post(
                "/api/v1/items",
                {
                    "title": "Deeply nested list",
                    "body": "\n".join("  " * depth + f"- level {depth}" for depth in range(40)),
                },
            )["id"],
            self.post(
                "/api/v1/items",
                {"title": "x" * 185 + " unbroken title", "body": "y" * 5000, "is_task": True},
            )["id"],
            self.post(
                "/api/v1/items",
                {
                    "title": "Release checklist <b>bold?</b> & <script>alert(1)</script>",
                    "is_task": True,
                    "project_id": project_ids[0],
                    "tags": ["release"],
                },
            )["id"],
        ]
        return made

    def attachments(self, item_id: str) -> None:
        for name, data in attachment_set(self.rng):
            self.post(
                f"/api/v1/items/{item_id}/attachments",
                {"file_name": name, "content_base64": base64.b64encode(data).decode()},
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8781")
    parser.add_argument("--items", type=int, default=300, help="generated items (2000+ for Map)")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)

    rng = random.Random(args.seed)
    with httpx.Client(base_url=args.base_url, timeout=60) as client:
        seeder = Seeder(client, rng)
        existing = seeder.existing_items()
        if existing:
            # A second run would stop half way at the first project name already taken.
            print(
                f"{args.base_url} already holds {existing} items; seed a new, empty server "
                "(start one with its own NOTESMCP_SQLITE_PATH).",
                file=sys.stderr,
            )
            return 2
        project_ids = seeder.projects()
        specials = seeder.specials(project_ids)
        seeder.attachments(specials[0])
        print(f"specials={specials}", flush=True)
        ids = seeder.items(args.items, project_ids)
        seeder.hierarchy_and_deps(ids)
    print(f"projects={len(project_ids)} items={len(ids) + len(specials)} specials={specials}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
