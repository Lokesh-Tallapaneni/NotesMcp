"""The hashed ``.s-xxxxxxx`` classes at the top of ds.css only shrink.

They are inline styles moved into the stylesheet (every declaration ``!important``). New styling
goes into named component rules, so the layer may lose classes but never gain one; a class nothing
uses is deleted; and nothing hooks onto a hash from outside the layer (a media rule, a page rule, a
test), because a hash changes whenever its declarations do.
"""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
DS = WEB / "static" / "ds.css"
TESTS = Path(__file__).resolve().parents[1]
HASH = re.compile(r"\bs-[0-9a-f]{7}\b")
LAYER_RULE = re.compile(r"^\.(s-[0-9a-f]{7}) \{$", re.MULTILINE)
# The layer's size when this guard was added; lower it as classes are folded into components.
MOST_CLASSES = 224


def _layer_and_rest() -> tuple[str, str]:
    css = DS.read_text(encoding="utf-8")
    last = list(LAYER_RULE.finditer(css))[-1]
    end = css.index("}\n", last.end()) + 2
    return css[:end], css[end:]


def _layer_classes() -> set[str]:
    layer, _ = _layer_and_rest()
    return set(LAYER_RULE.findall(layer))


def _users() -> str:
    paths = [*WEB.rglob("*.js"), *WEB.rglob("*.html"), *WEB.parent.rglob("*.py")]
    return "\n".join(p.read_text(encoding="utf-8") for p in paths)


def test_the_layer_never_grows() -> None:
    assert len(_layer_classes()) <= MOST_CLASSES


def test_every_class_in_the_layer_is_used() -> None:
    users = _users()
    unused = sorted(c for c in _layer_classes() if c not in users)
    assert unused == [], f"delete these unused classes from ds.css: {unused}"


def test_nothing_outside_the_layer_hooks_onto_a_hash() -> None:
    _, rest = _layer_and_rest()
    assert HASH.findall(rest) == []
    hooked = {
        p.name: HASH.findall(p.read_text(encoding="utf-8"))
        for p in TESTS.rglob("*.py")
        if p.name != Path(__file__).name
    }
    assert {name: found for name, found in hooked.items() if found} == {}
