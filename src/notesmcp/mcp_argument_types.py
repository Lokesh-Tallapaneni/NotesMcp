"""Type-check MCP tool arguments before Veloce binds them, naming every wrong one at once.

Since Veloce 0.25 a route tool's binding error goes through the app's
``RequestValidationError`` handler, so the shape is already ``{code, message, details}``; but
binding stops at the first wrong argument and its message repeats the name ("Invalid value for
limit: ..."). Running Veloce's per-argument coercion here, with the same rules, refuses every
wrong-typed argument in one answer, so an agent fixes them all in one retry. A body flag that
is not a JSON boolean is refused earlier and alone (``mcp_surface._require_booleans``).
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError as PydanticValidationError
from veloce._handler_plan import K_BODY_MODEL, K_PARAM_MARKER, K_QUERY, K_QUERY_LIST
from veloce.contrib.mcp.plan_bridge import _coerce_argument
from veloce.exceptions import RequestValidationError

# The slot kinds Veloce fills from a tool argument of the same name.
_ARGUMENT_KINDS = frozenset({K_BODY_MODEL, K_PARAM_MARKER, K_QUERY, K_QUERY_LIST})


def argument_slots(slots: Any) -> tuple[Any, ...]:
    """The handler slots a tool argument binds to, in the plan's order."""
    return tuple(s for s in slots if s.kind in _ARGUMENT_KINDS)


def check_argument_types(slots: tuple[Any, ...], supplied: dict[str, Any]) -> None:
    """Raise one ``RequestValidationError`` naming every supplied argument of the wrong type."""
    errors: list[dict[str, Any]] = []
    for slot in slots:
        if slot.name not in supplied:
            continue
        try:
            _coerce_argument(slot, supplied[slot.name])
        except RequestValidationError as err:
            errors.extend(_without_name(slot.name, e) for e in err.errors)
        except (TypeError, ValueError) as err:
            errors.extend(_errors_of(slot.name, err))
    if errors:
        raise RequestValidationError(errors)


def _without_name(name: str, error: dict[str, Any]) -> dict[str, Any]:
    """Drop Veloce's "Invalid value for <name>: " lead, since the field already names it."""
    msg = str(error.get("msg", ""))
    return {**error, "msg": msg.removeprefix(f"Invalid value for {name}: ")}


def _errors_of(name: str, err: Exception) -> list[dict[str, Any]]:
    """A model's own field errors under the argument's name, else the one message."""
    cause = err.__cause__
    if isinstance(cause, PydanticValidationError):
        return [
            {"loc": [name, *e["loc"]], "msg": e["msg"], "type": e["type"]}
            for e in cause.errors(include_url=False)
        ]
    message = str(err)
    reason = message.removeprefix(f"{name} ") if message.startswith(f"{name} ") else message
    return [{"loc": [name], "msg": reason, "type": "value_error"}]
