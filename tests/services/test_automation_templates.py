"""Automation templates: sandboxed, limited, forgiving about missing fields, secrets as markers."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.services.automation_templates import (
    MAX_OUTPUT_CHARS,
    MAX_TEMPLATE_CHARS,
    TemplateEngine,
    fill_secrets,
    mask_secrets,
    secrets_named,
)

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
ENGINE = TemplateEngine(ZoneInfo("Asia/Kolkata"), lambda: NOW)
CONTEXT = {
    "item": {"title": "Pay *rent*", "tags": ["money"], "due": "2026-12-31T03:30:00+00:00"},
    "who": {"name": "Sam", "kind": "agent"},
    "event": {"name": "item.completed", "at": "2026-12-25T07:00:00+00:00"},
}


def render(text: str, **kwargs: object) -> str:
    return ENGINE.render_now(text, CONTEXT, field="message", **kwargs)  # type: ignore[arg-type]


def test_fields_render_and_a_missing_one_is_empty() -> None:
    assert render("{{ who.name }} did {{ item.title }}") == "Sam did Pay *rent*"
    assert render("[{{ item.nothing.deeper }}][{{ nowhere }}]") == "[][]"


@pytest.mark.parametrize(
    "escape",
    [
        "{{ ''.__class__.__mro__ }}",
        "{{ item.__class__ }}",
        "{{ cycler.__init__.__globals__ }}",
        "{{ item.tags.append('x') }}",
        "{{ range.__globals__ }}",
        "{% for c in ''.__class__.__base__.__subclasses__() %}{{ c }}{% endfor %}",
    ],
)
def test_the_sandbox_refuses_reaching_past_the_data(escape: str) -> None:
    with pytest.raises(ValidationError) as err:
        render(escape)
    assert err.value.field == "message"


def test_a_template_that_is_not_jinja_names_its_line() -> None:
    with pytest.raises(ValidationError) as err:
        ENGINE.check("first\n{{ item.title ", field="message")
    assert err.value.reason.startswith("line 2:")


@pytest.mark.parametrize(
    "text",
    [
        "x" * (MAX_TEMPLATE_CHARS + 1),
        "{% for i in range(5000) %}.{% endfor %}",
        "{{ 'abc' * 100000 }}",
        "{{ 2 ** 100000 }}",
        "{% for i in range(1000) %}{% for j in range(1000) %}..{% endfor %}{% endfor %}",
    ],
    ids=["too long", "range past the cap", "repeat", "power", "output past the cap"],
)
def test_limits_hold(text: str) -> None:
    with pytest.raises(ValidationError):
        render(text)


def test_output_stops_at_the_cap_while_it_is_produced() -> None:
    with pytest.raises(ValidationError) as err:
        render("{% for i in range(999) %}{{ 'y' * 100 }}{% endfor %}")
    assert str(MAX_OUTPUT_CHARS) in err.value.reason


def test_secrets_render_as_markers_and_are_filled_only_at_send_time() -> None:
    body = render(
        '{"chat": "{{ secrets.chat_id }}", "t": {{ item.title | tojson }}}',
        secrets=["chat_id"],
    )
    assert "123" not in body and secrets_named(body) == ["chat_id"]
    assert mask_secrets(body).startswith('{"chat": "{{ secrets.chat_id }}"')
    filled = fill_secrets(body, {"chat_id": 'a"b'}, json_string=True)
    assert json.loads(filled) == {"chat": 'a"b', "t": "Pay *rent*"}


def test_a_secret_the_channel_does_not_keep_is_refused() -> None:
    with pytest.raises(ValidationError) as err:
        render("{{ secrets.token }}", secrets=["chat_id"])
    assert "token" in err.value.reason
    with pytest.raises(ValidationError):
        fill_secrets("__NOTESMCP_SECRET_gone__", {})


def test_the_filters() -> None:
    assert render("{{ item.due | date('%d %b %H:%M') }}") == "31 Dec 09:00"  # in IST
    assert render("{{ event.at | ago }}") == "3 hours ago"
    assert render("{{ item.title | escape_markdown }}") == r"Pay \*rent\*"
    assert render("{{ item.title | markdown_to_text }}") == "Pay rent"
    assert render("{{ '[site](https://x.example) **b**' | markdown_to_text }}") == "site b"
    assert render("{{ '<b>' | escape_html }}") == "&lt;b&gt;"
    assert render("{{ item.title | truncate(6, true, '…', 0) }}") == "Pay *…"


def test_an_expression_condition() -> None:
    assert ENGINE.matches("'money' in item.tags and who.kind == 'agent'", CONTEXT, field="x")
    assert not ENGINE.matches("item.missing", CONTEXT, field="x")
    with pytest.raises(ValidationError):
        ENGINE.check_expression("item.title ==", field="conditions.expression")


async def test_rendering_runs_off_the_event_loop() -> None:
    assert await ENGINE.render("{{ who.name }}", CONTEXT, field="message") == "Sam"
    assert await asyncio.wait_for(ENGINE.render("ok", {}, field="m"), 5) == "ok"
