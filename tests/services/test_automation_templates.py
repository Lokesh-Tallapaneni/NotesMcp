"""Automation templates: sandboxed, limited, forgiving about missing fields, secrets as markers."""

from __future__ import annotations

import asyncio
import json
import time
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
    new_mark,
    secret_marker,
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


def test_a_date_outside_the_calendar_here_shows_as_it_is_stored() -> None:
    assert render("{{ '9999-12-31T23:59:59+00:00' | date }}") == "9999-12-31T23:59:59+00:00"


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
    mark = new_mark()
    body = render(
        '{"chat": "{{ secrets.chat_id }}", "t": {{ item.title | tojson }}}',
        secrets=["chat_id"],
        mark=mark,
    )
    assert json.loads(body) == {"chat": secret_marker(mark, "chat_id"), "t": "Pay *rent*"}
    assert mask_secrets(body, mark=mark).startswith('{"chat": "{{ secrets.chat_id }}"')
    filled = fill_secrets(body, {"chat_id": 'a"b'}, mark=mark, json_string=True)
    assert json.loads(filled) == {"chat": 'a"b', "t": "Pay *rent*"}


def test_only_markers_with_the_renders_own_mark_are_filled() -> None:
    mark, other = new_mark(), new_mark()
    spelled = f"__NOTESMCP_SECRET_{other}_token__ __NOTESMCP_SECRET_token__"
    assert fill_secrets(spelled, {"token": "real"}, mark=mark) == spelled


def test_a_secret_the_channel_does_not_keep_is_refused() -> None:
    with pytest.raises(ValidationError) as err:
        render("{{ secrets.token }}", secrets=["chat_id"], mark=new_mark())
    assert "token" in err.value.reason
    mark = new_mark()
    with pytest.raises(ValidationError):
        fill_secrets(f"__NOTESMCP_SECRET_{mark}_gone__", {}, mark=mark)


def test_the_filters() -> None:
    assert render("{{ item.due | date('%d %b %H:%M') }}") == "31 Dec 09:00"  # in IST
    assert render("{{ event.at | ago }}") == "3 hours ago"
    assert render("{{ item.title | escape_markdown }}") == r"Pay \*rent\*"
    assert render("{{ item.title | markdown_to_text }}") == "Pay rent"
    assert render("{{ '[site](https://x.example) **b**' | markdown_to_text }}") == "site b"
    assert render("{{ '<b>' | escape_html }}") == "&lt;b&gt;"
    assert render("{{ item.title | truncate(6, true, '…', 0) }}") == "Pay *…"


def test_an_expression_condition() -> None:
    assert ENGINE.matches_now("'money' in item.tags and who.kind == 'agent'", CONTEXT, field="x")
    assert not ENGINE.matches_now("item.missing", CONTEXT, field="x")
    with pytest.raises(ValidationError):
        ENGINE.check_expression("item.title ==", field="conditions.expression")


@pytest.mark.parametrize(
    "text",
    [
        "{% for a in range(1000) %}{% for b in range(1000) %}{% for c in range(1000) %}"
        "{% endfor %}{% endfor %}{% endfor %}",
        "{% set s = 'x' * 1000 %}{% for a in s %}{% for b in s %}{% for c in s %}"
        "{% endfor %}{% endfor %}{% endfor %}",
        "{{ ''.ljust(2000000000) }}",
        "{{ 'x' | center(2000000000) }}",
        "{{ '{:>999999999}'.format(1) }}",
        "{{ '{:{w}}'.format(1, w=999999999) }}",
        "{{ '%999999999d' % 1 }}",
        "{{ '%*d' % (999999999, 1) }}",
        "{{ ((9 ** 100) ** 100) ** 100 }}",
        "{% set a = 'x' * 60000 %}{% set b = a ~ a ~ a ~ a %}{% set c = b ~ b ~ b ~ b %}"
        "{% set d = c ~ c ~ c ~ c %}{{ d | length }}",
        "{% set a = 'x' * 60000 %}{% set b %}{{ a }}{{ a }}{{ a }}{{ a }}{% endset %}"
        "{% set c %}{{ b }}{{ b }}{{ b }}{{ b }}{% endset %}"
        "{% set d %}{{ c }}{{ c }}{{ c }}{{ c }}{% endset %}{{ d | length }}",
        "{{ ('x' * 1000) | replace('x', 'y' * 2000) }}",
        "{{ ('x' * 1000).replace('x', 'y' * 2000) }}",
        "{{ ['x' * 60000] * 1000 }}",
        "{{ (('a\\n' * 30000) | indent(1000)) | length }}",
        "{{ '%(v)999999999s' % {'v': 'x'} }}",
        "{{ '%(v)999999999s' | format(v='x') }}",
        "{{ 'x'['ljust'](2000000000) }}",
        "{{ '{:>999999999}'['format'](1) }}",
    ],
    ids=[
        "nested range loops",
        "nested string loops",
        "ljust width",
        "center width",
        "format width",
        "nested format width",
        "percent width",
        "percent star",
        "huge int",
        "concat chain",
        "block set chain",
        "replace filter",
        "replace method",
        "list repeat",
        "indent",
        "percent mapping key",
        "format filter mapping key",
        "ljust by subscript",
        "format by subscript",
    ],
)
def test_a_template_cannot_tie_up_the_server(text: str) -> None:
    started = time.monotonic()
    with pytest.raises(ValidationError):
        render(text)
    assert time.monotonic() - started < 3


@pytest.mark.parametrize(
    "expression", ["((9 ** 100) ** 100) ** 100 > 0", "1 / 0", "item.title.ljust(999999999)"]
)
def test_a_condition_that_fails_is_a_validation_error_in_its_budget(expression: str) -> None:
    started = time.monotonic()
    with pytest.raises(ValidationError):
        ENGINE.matches_now(expression, CONTEXT, field="conditions.expression")
    assert time.monotonic() - started < 1


@pytest.mark.parametrize(
    "text",
    ["[" * 60_000, "*" * 60_000, "*a" * 30_000, "[x](" * 15_000],
    ids=["brackets", "stars", "star-letters", "open-links"],
)
def test_markdown_to_text_stays_fast_on_hostile_text(text: str) -> None:
    started = time.monotonic()
    ENGINE.render_now("{{ body | markdown_to_text | length }}", {"body": text}, field="m")
    assert time.monotonic() - started < 1


def test_ordinary_templates_still_render() -> None:
    text = (
        "{% for t in item.tags %}#{{ t }} {% endfor %}{{ item.title ~ '!' }} "
        "{{ '{:>5}'.format('ab') }}|{{ '%03d' % 7 }}|{{ 'a,b' | replace(',', ' & ') }}|"
        "{{ ['x', 'y'] | join('-') }}|{% set s %}{{ who.name }}{% endset %}{{ s }}"
    )
    assert render(text) == "#money Pay *rent*!    ab|007|a & b|x-y|Sam"


async def test_rendering_runs_off_the_event_loop() -> None:
    assert await ENGINE.render("{{ who.name }}", CONTEXT, field="message") == "Sam"
    assert await asyncio.wait_for(ENGINE.render("ok", {}, field="m"), 5) == "ok"


@pytest.mark.parametrize(
    "text",
    [
        "{{ '%(v)2000s' % {'v': 'x'} }}",
        "{{ '%(v)2000s' | format(v='x') }}",
        "{{ 'x'['ljust'](2000) }}",
        "{{ '{:>2000}'['format'](1) }}",
    ],
    ids=[
        "percent mapping key",
        "format filter mapping key",
        "ljust by subscript",
        "format by subscript",
    ],
)
def test_a_width_is_refused_before_it_is_built_however_it_is_reached(text: str) -> None:
    with pytest.raises(ValidationError) as err:
        render(text)
    assert "width" in err.value.reason


def test_a_long_hostile_percent_format_is_checked_in_one_pass() -> None:
    started = time.monotonic()
    with pytest.raises(ValidationError):
        render("{{ ('%(' * 100000) % {} }}")
    assert time.monotonic() - started < 1
