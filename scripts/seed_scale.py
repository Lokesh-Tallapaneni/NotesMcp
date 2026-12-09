"""Seed a throwaway NotesMCP database with a deterministic, real-life-shaped dataset.

Used for performance audits (`claudedocs/audit-performance-web.md`). The schema comes from the
app's own migrations (``UnifiedCache.migrate``); rows are bulk-inserted in one transaction and the
search index is rebuilt once at the end with the same SQL the migration uses.

    uv run python scripts/seed_scale.py --db /tmp/perf/notes.db                 # industry
    uv run python scripts/seed_scale.py --db /tmp/perf/notes.db --profile small
    uv run python scripts/seed_scale.py --db /tmp/perf/notes.db --profile stress

Profiles (``industry``): 400 projects in 4 levels, 15,000 tasks, 5,000 notes with markdown bodies
of 0.2-20 KB, 600 tags, 12,000 comments and 40,000 other change events (both in the change log,
the only place local items keep them), 5,000 dependency/link/parent edges, 1,500 small attachments,
due dates over -90..+180 days with about 5% of items overdue. ``small`` is 1/20 of that and
``stress`` four times. The same ``--seed`` and ``--anchor`` always produce the same rows.

Refuses to write into an existing file unless ``--force`` is given: point it at a temp directory.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from _sample_files import SPEC_PAGES, jpeg_rotated, pdf, png

from notesmcp.cache.unified import UnifiedCache

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


@dataclass(frozen=True, slots=True)
class Profile:
    projects: int
    tasks: int
    notes: int
    tags: int
    comments: int
    events: int
    edges: int
    attachments: int


PROFILES = {
    "small": Profile(40, 750, 250, 60, 600, 2000, 250, 75),
    "industry": Profile(400, 15_000, 5_000, 600, 12_000, 40_000, 5_000, 1_500),
    "stress": Profile(1_600, 60_000, 20_000, 2_400, 48_000, 160_000, 20_000, 6_000),
}

_KEYS = ["PLAT", "WEB", "API", "MOB", "DATA", "OPS", "SEC", "INFRA", "BILL", "AUTH", "SRCH", "UX"]
_VERBS = [
    "Fix",
    "Investigate",
    "Add",
    "Remove",
    "Refactor",
    "Migrate",
    "Document",
    "Upgrade",
    "Review",
    "Speed up",
    "Harden",
    "Split",
    "Deprecate",
    "Backfill",
    "Instrument",
    "Retry",
    "Cache",
]
_OBJECTS = [
    "token refresh",
    "checkout flow",
    "search ranking",
    "invoice export",
    "webhook retries",
    "user onboarding",
    "rate limiter",
    "audit log",
    "password reset",
    "billing reconciliation",
    "feature flags",
    "release pipeline",
    "SSO login",
    "CSV import",
    "push notifications",
    "dashboard filters",
    "on-call runbook",
    "database failover",
    "image thumbnails",
    "session timeout",
    "GDPR export",
    "pagination",
    "error budget",
    "build cache",
]
_TAILS = [
    "when the network drops",
    "for large accounts",
    "on Safari 17",
    "after the v2 cut-over",
    "under load",
    "in the EU region",
    "for archived projects",
    "behind the proxy",
    "with SSO enabled",
    "on first run",
    "for paid plans",
    "during the nightly job",
    "",
]
_TAG_WORDS = [
    "backend",
    "frontend",
    "bug",
    "perf",
    "security",
    "infra",
    "docs",
    "design",
    "mobile",
    "billing",
    "auth",
    "search",
    "data",
    "ops",
    "release",
    "customer",
    "tech-debt",
    "flaky",
    "q1",
    "q2",
    "q3",
    "q4",
    "p0",
    "p1",
    "p2",
    "blocked",
    "spike",
    "research",
    "ux",
    "a11y",
]
_WORDS = [
    "the",
    "service",
    "retries",
    "the",
    "request",
    "with",
    "exponential",
    "backoff",
    "and",
    "records",
    "the",
    "attempt",
    "in",
    "the",
    "audit",
    "log",
    "so",
    "support",
    "can",
    "see",
    "what",
    "happened",
    "when",
    "a",
    "customer",
    "reports",
    "a",
    "failed",
    "payment",
    "we",
    "should",
    "keep",
    "the",
    "old",
    "endpoint",
    "for",
    "one",
    "release",
    "and",
    "remove",
    "it",
    "after",
    "metrics",
    "confirm",
    "nobody",
    "calls",
    "it",
    "anymore",
    "latency",
    "p95",
    "regressed",
    "after",
    "the",
    "deploy",
    "and",
    "the",
    "flame",
    "graph",
    "points",
    "at",
    "json",
    "serialisation",
    "of",
    "the",
    "full",
    "payload",
    "instead",
    "of",
    "the",
    "summary",
    "fields",
]
_OPS_WITH_DIFF = [
    ("update_item", "title"),
    ("set_body", "body"),
    ("mark_done", "done"),
    ("mark_undone", "done"),
    ("set_due", "due_at"),
    ("snooze", "snoozed_until"),
    ("set_project", "project_id"),
    ("add_tags", "tags"),
    ("archive_item", "archived"),
]


def _seed_diff(rng: random.Random, op: str, field: str, at: datetime) -> list[Any]:
    """A before/after pair shaped like the change log's: ISO or null dates, real bools, lists for tags."""
    if field in ("due_at", "snoozed_until"):
        before = rng.choice([None, _iso(at - timedelta(days=rng.randint(1, 9)))])
        return [before, _iso(at + timedelta(days=rng.randint(1, 30)))]
    if field == "done":
        return [op == "mark_undone", op != "mark_undone"]
    if field == "archived":
        return [False, True]
    if field == "tags":
        return [["work"], ["work", rng.choice(["urgent", "later", "review"])]]
    return [f"old {field}", f"new {field}"]


_ACTORS = [
    ("local", "dashboard", 0),
    ("ak_cl4u", "Claude Code", 1),
    ("ak_cur5", "Cursor", 1),
    ("ak_ph0n", "Phone", 0),
    ("system", "system", 0),
]


def _ulid(ts_ms: int, rng: random.Random) -> str:
    value = (ts_ms << 80) | rng.getrandbits(80)
    return "".join(_CROCKFORD[(value >> (5 * i)) & 0x1F] for i in range(25, -1, -1))


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _sentence(rng: random.Random, n: int) -> str:
    start = rng.randrange(len(_WORDS))
    words = [_WORDS[(start + k) % len(_WORDS)] for k in range(n)]
    return " ".join(words).capitalize() + "."


def _body(rng: random.Random, target: int, links: list[str]) -> str:
    """Markdown of roughly ``target`` bytes: headings, lists, a code block, links."""
    parts: list[str] = []
    size = 0
    section = 0
    while size < target:
        section += 1
        block = rng.random()
        if block < 0.15:
            text = f"## Section {section}\n"
        elif block < 0.4:
            text = "\n".join(f"- {_sentence(rng, rng.randint(4, 12))}" for _ in range(3)) + "\n"
        elif block < 0.5:
            text = "```python\nfor attempt in range(3):\n    response = client.post(url)\n```\n"
        elif block < 0.6 and links:
            text = f"See [related ticket]({rng.choice(links)}) and the runbook.\n"
        elif block < 0.65:
            text = "| field | before | after |\n|---|---|---|\n| p95 | 420 ms | 180 ms |\n"
        else:
            text = _sentence(rng, rng.randint(12, 40)) + "\n"
        parts.append(text)
        size += len(text) + 1
    return "\n".join(parts)[:target]


def _body_size(rng: random.Random) -> int:
    """0.2-20 KB, log-normal: most bodies are short, a few are long design docs."""
    return int(min(20_480, max(200, rng.lognormvariate(7.2, 1.0))))


async def _drop_triggers(conn: object) -> list[str]:
    sqls: list[str] = []
    async with conn.execute(  # type: ignore[attr-defined]
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'items_search%'"
    ) as cur:
        rows = [(r[0], r[1]) async for r in cur]
    for name, sql in rows:
        sqls.append(sql)
        await conn.execute(f'DROP TRIGGER "{name}"')  # type: ignore[attr-defined]
    return sqls


def _search_backfill_sql() -> str:
    """The final backfill INSERT of migration 0013, so the index matches what the app builds."""
    from notesmcp.cache import unified

    text = (Path(unified.__file__).parent / "migrations" / "0013_search_index.sql").read_text()
    match = re.search(r"\n(INSERT INTO items_search\(rowid.*?FROM items i;)\s*$", text, re.S)
    if match is None:
        raise RuntimeError("could not find the search backfill in migration 0013")
    return match.group(1)


async def seed(db: Path, profile: Profile, seed_value: int, anchor: date) -> dict[str, int]:
    rng = random.Random(seed_value)
    now = datetime(anchor.year, anchor.month, anchor.day, 12, tzinfo=UTC)
    attachments_dir = db.parent / "attachments"
    attachments_dir.mkdir(parents=True, exist_ok=True)
    cache = UnifiedCache(path=str(db), attachments_path=attachments_dir)
    await cache.open()
    await cache.migrate()
    conn = cache._require_conn()
    triggers = await _drop_triggers(conn)
    await conn.execute("BEGIN")

    # Noon keeps due days the same in every zone; past events count back from the day's start, so a
    # seed made on the anchor day never stamps a change later than the moment it runs.
    day_start = now - timedelta(hours=12)

    def stamp(days_ago: float) -> datetime:
        return day_start - timedelta(days=days_ago)

    # Projects: 4 levels, roughly 1:3:9:27 of the total.
    projects: list[tuple[str, str | None, str, int]] = []
    level_sizes = [max(1, profile.projects * k // 40) for k in (1, 3, 9)]
    level_sizes.append(profile.projects - sum(level_sizes))
    parents: list[str | None] = [None]
    for level, size in enumerate(level_sizes):
        current: list[str | None] = []
        for n in range(size):
            pid = _ulid(int(stamp(700 - level).timestamp() * 1000), rng)
            key = _KEYS[n % len(_KEYS)]
            name = f"{key} {['Program', 'Epic', 'Workstream', 'Sprint'][level]} {n + 1}"
            projects.append((pid, rng.choice(parents), name, int(rng.random() < 0.04)))
            current.append(pid)
        parents = current
    await conn.executemany(
        "INSERT INTO projects (id, source, external_id, parent_id, name, archived, created_at, "
        "updated_at) VALUES (?, 'local', ?, ?, ?, ?, ?, ?)",
        [
            (p, p, parent, name, arch, _iso(stamp(700)), _iso(stamp(30)))
            for p, parent, name, arch in projects
        ],
    )
    project_ids = [p[0] for p in projects]
    leaf_projects = project_ids[-level_sizes[-1] :] + project_ids[-level_sizes[-2] :]

    tags = [
        (
            _ulid(int(stamp(800).timestamp() * 1000), rng),
            f"{_TAG_WORDS[n % len(_TAG_WORDS)]}-{n // len(_TAG_WORDS)}"
            if n >= len(_TAG_WORDS)
            else _TAG_WORDS[n],
        )
        for n in range(profile.tags)
    ]
    await conn.executemany("INSERT INTO tags (id, name) VALUES (?, ?)", tags)
    # Tag popularity is skewed: a few tags are on thousands of items.
    tag_weights = [1 / (k + 1) ** 0.9 for k in range(len(tags))]

    total = profile.tasks + profile.notes
    items: list[tuple[object, ...]] = []
    item_ids: list[str] = []
    open_tasks: list[str] = []
    overdue_target = int(total * 0.05)
    overdue = 0
    for n in range(total):
        is_task = n < profile.tasks
        created = stamp(rng.uniform(0, 730))
        iid = _ulid(int(created.timestamp() * 1000), rng)
        key = rng.choice(_KEYS)
        title = (
            f"[{key}-{1000 + n}] {rng.choice(_VERBS)} {rng.choice(_OBJECTS)} {rng.choice(_TAILS)}"
        ).strip()
        if not is_task:
            title = f"{rng.choice(_OBJECTS).capitalize()} notes {n}"
        links = [f"/item/{rng.choice(item_ids)}" for _ in range(2)] if item_ids else []
        body = _body(rng, _body_size(rng), links)
        done = is_task and rng.random() < 0.45
        due: datetime | None = None
        if is_task and not done and overdue < overdue_target and rng.random() < 0.2:
            due = stamp(rng.uniform(1, 90))
            overdue += 1
        elif is_task and rng.random() < 0.6:
            due = now + timedelta(days=rng.uniform(0, 180))
        done_at = stamp(rng.uniform(0, 120)) if done else None
        snoozed = (
            now + timedelta(days=rng.uniform(1, 20)) if (not done and rng.random() < 0.02) else None
        )
        archived = int(rng.random() < 0.03)
        project = rng.choice(leaf_projects) if rng.random() < 0.85 else None
        updated = max(created, stamp(rng.uniform(0, 60)))
        items.append(
            (
                iid,
                "local",
                iid,
                title,
                body,
                int(is_task),
                int(done),
                _iso(done_at) if done_at else None,
                _iso(due) if due else None,
                _iso(snoozed) if snoozed else None,
                project,
                int(rng.random() < 0.3),
                archived,
                _iso(created),
                _iso(updated),
            )
        )
        item_ids.append(iid)
        if is_task and not done and not archived:
            open_tasks.append(iid)
    await conn.executemany(
        "INSERT INTO items (id, source, external_id, title, body, is_task, done, done_at, due_at, "
        "snoozed_until, project_id, assigned_to_me, archived, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        items,
    )

    item_tags: set[tuple[str, str]] = set()
    for iid in item_ids:
        for tag in rng.choices(tags, weights=tag_weights, k=rng.choice([0, 1, 2, 2, 3, 4])):
            item_tags.add((iid, tag[0]))
    await conn.executemany(
        "INSERT INTO item_tags (item_id, tag_id) VALUES (?, ?)", sorted(item_tags)
    )

    # Edges: half dependencies, 30% links, 20% parent/child.
    deps: set[tuple[str, str]] = set()
    while len(deps) < profile.edges // 2:
        a, b = rng.sample(open_tasks if rng.random() < 0.7 else item_ids[: profile.tasks], 2)
        deps.add((a, b))
    await conn.executemany(
        "INSERT INTO dependencies (blocker_id, blocked_id) VALUES (?, ?)", sorted(deps)
    )
    links: set[tuple[str, str]] = set()
    while len(links) < profile.edges * 3 // 10:
        a, b = rng.sample(item_ids, 2)
        links.add((a, b))
    await conn.executemany(
        "INSERT INTO item_links (from_item_id, to_item_id, link_type, created_at) "
        "VALUES (?, ?, 'relates', ?)",
        [(a, b, _iso(stamp(rng.uniform(0, 300)))) for a, b in sorted(links)],
    )
    children = rng.sample(item_ids[: profile.tasks], profile.edges // 5)
    await conn.executemany(
        "UPDATE items SET parent_item_id = ? WHERE id = ?",
        [(rng.choice(item_ids[: profile.tasks]), c) for c in children],
    )

    # Change log: one add_item per item counts toward the events; comments come on top.
    changes: list[tuple[object, ...]] = []
    for iid, row in zip(item_ids, items, strict=True):
        created = datetime.fromisoformat(str(row[13]))
        if (now - created).days <= 85:
            changes.append(
                (
                    iid,
                    "add_item",
                    "local",
                    "dashboard",
                    None,
                    _iso(created),
                    json.dumps({"__created__": [None, row[3]]}),
                    0,
                    None,
                )
            )
    unreviewed_budget = max(10, profile.events // 130)
    while len(changes) < profile.events:
        op, field = rng.choice(_OPS_WITH_DIFF)
        actor, label, agent = rng.choices(_ACTORS, weights=[50, 20, 8, 10, 12])[0]
        at = stamp(rng.uniform(0, 85))
        diff = {field: _seed_diff(rng, op, field, at)}
        reviewed = None if (agent and unreviewed_budget > 0 and rng.random() < 0.2) else _iso(at)
        if reviewed is None:
            unreviewed_budget -= 1
        changes.append(
            (
                rng.choice(item_ids),
                op,
                actor,
                label,
                f"req-{len(changes)}",
                _iso(at),
                json.dumps(diff),
                agent,
                reviewed,
            )
        )
    for n in range(profile.comments):
        actor, label, agent = rng.choices(_ACTORS, weights=[50, 20, 8, 10, 12])[0]
        changes.append(
            (
                rng.choice(item_ids),
                "add_comment",
                actor,
                label,
                f"cmt-{n}",
                _iso(stamp(rng.uniform(0, 85))),
                None,
                agent,
                None,
            )
        )
    changes.sort(key=lambda c: str(c[5]))
    await conn.executemany(
        "INSERT INTO item_changes (item_id, op, actor_prefix, actor_label, request_id, at, diff, "
        "by_agent, reviewed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        changes,
    )

    attachments: list[tuple[object, ...]] = []
    for n in range(profile.attachments):
        aid = _ulid(int(stamp(rng.uniform(0, 300)).timestamp() * 1000), rng)
        kind = rng.choice(
            [
                ("txt", "text/plain"),
                ("png", "image/png"),
                ("pdf", "application/pdf"),
                ("jpg", "image/jpeg"),
            ]
        )
        # Real files: a multi-page PDF with text, a PNG, and a JPEG with EXIF rotation.
        content = {
            "txt": b"Plain text notes. Second line. " * rng.randint(5, 200),
            "png": png(rng.randint(40, 400), rng.randint(40, 300), (40, 90, 160)),
            "pdf": pdf(SPEC_PAGES),
            "jpg": jpeg_rotated(),
        }[kind[0]]
        size = len(content)
        (attachments_dir / aid).write_bytes(content)
        attachments.append(
            (
                aid,
                rng.choice(item_ids),
                "local",
                None,
                f"file-{n}.{kind[0]}",
                kind[1],
                size,
                None,
                aid,
                "dashboard",
                _iso(stamp(rng.uniform(0, 300))),
            )
        )
    await conn.executemany(
        "INSERT INTO attachments (id, item_id, source, external_id, file_name, mime_type, "
        "size_bytes, upstream_url, stored_name, added_by, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        attachments,
    )

    tasks_only = item_ids[: profile.tasks]
    await conn.executemany(
        "INSERT INTO item_priorities (item_id, level, set_at) VALUES (?, ?, ?)",
        [
            (i, rng.choice(["urgent", "high", "medium", "low"]), _iso(now))
            for i in rng.sample(tasks_only, len(tasks_only) * 3 // 10)
        ],
    )
    await conn.executemany(
        "INSERT INTO pinned_items (item_id, pinned_at) VALUES (?, ?)",
        [(i, _iso(now)) for i in rng.sample(item_ids[profile.tasks :], min(20, profile.notes))],
    )
    await conn.executemany(
        "INSERT INTO item_plans (item_id, plan_date, evening, set_at) VALUES (?, ?, 0, ?)",
        [
            (i, anchor.isoformat(), _iso(now))
            for i in rng.sample(open_tasks, min(15, len(open_tasks)))
        ],
    )
    await conn.executemany(
        "INSERT INTO project_updates (id, project_id, author, body, health, created_at) "
        "VALUES (?, ?, 'dashboard', ?, ?, ?)",
        [
            (
                _ulid(int(stamp(k).timestamp() * 1000), rng),
                rng.choice(project_ids),
                _sentence(rng, 20),
                rng.choice(["on_track", "at_risk", "off_track"]),
                _iso(stamp(k)),
            )
            for k in range(profile.projects // 2)
        ],
    )

    await conn.execute("DELETE FROM items_search")
    await conn.execute(_search_backfill_sql())
    for sql in triggers:
        await conn.execute(sql)
    await conn.execute("COMMIT")
    await cache.close()
    return {
        "projects": len(projects),
        "items": total,
        "tasks": profile.tasks,
        "notes": profile.notes,
        "overdue": overdue,
        "tags": len(tags),
        "item_tags": len(item_tags),
        "changes": len(changes),
        "dependencies": len(deps),
        "links": len(links),
        "parents": len(children),
        "attachments": len(attachments),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, required=True, help="SQLite file to create")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="industry")
    parser.add_argument("--seed", type=int, default=20261126)
    parser.add_argument(
        "--anchor",
        type=date.fromisoformat,
        default=datetime.now(UTC).date(),
        help="the 'today' dates are relative to (YYYY-MM-DD)",
    )
    parser.add_argument("--force", action="store_true", help="replace an existing file")
    args = parser.parse_args()
    if args.db.exists():
        if not args.force:
            print(f"{args.db} exists; pass --force to replace it", file=sys.stderr)
            return 2
        for suffix in ("", "-wal", "-shm"):
            Path(f"{args.db}{suffix}").unlink(missing_ok=True)
    args.db.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    counts = asyncio.run(seed(args.db, PROFILES[args.profile], args.seed, args.anchor))
    size_mb = args.db.stat().st_size / 1e6
    print(
        json.dumps(
            {**counts, "db_mb": round(size_mb, 1), "seconds": round(time.monotonic() - started, 1)}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
