"""A route named in the source's own docs (``DELETE /api/v1/settings/sessions``) still exists.

A docstring that names a removed or renamed route misleads the next change. Provider folders
name their services' own APIs (Todoist's ``/api/v1/comments``), so they are not read.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "notesmcp"
_MENTION = re.compile(
    r"\b(GET|POST|PUT|PATCH|DELETE) (/api/(?:v1|ui)/[A-Za-z0-9_{}/.\-]*[A-Za-z0-9_}])"
)
_PARAM = re.compile(r"\{[^}]*\}")


def _routes() -> set[str]:
    lines = (ROOT / "tests" / "web" / "api_routes.txt").read_text(encoding="utf-8").splitlines()
    return {_PARAM.sub("{}", line.strip()) for line in lines if line.strip()}


def _mentions() -> list[tuple[str, str]]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        if (SRC / "sources") in path.parents:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for method, route in _MENTION.findall(line):
                where = f"{path.relative_to(SRC).as_posix()}:{number}"
                found.append((where, f"{method} {_PARAM.sub('{}', route)}"))
    return found


def test_every_route_the_source_names_is_served() -> None:
    routes = _routes()
    mentions = _mentions()
    assert mentions, "the scan found no route mentions; is the pattern still right?"
    assert [(where, named) for where, named in mentions if named not in routes] == []


def test_a_renamed_route_in_a_docstring_is_caught() -> None:
    assert _MENTION.findall("(``POST /api/v1/settings/sessions/revoke``)") == [
        ("POST", "/api/v1/settings/sessions/revoke")
    ]
    assert "POST /api/v1/settings/sessions/revoke" not in _routes()
