# Adding an agent runtime

This page shows how to let NotesMCP run another agent program, beside Claude Code, Codex, Hermes Agent and OpenCode. You need it when you want the Agents page to start, talk to and stop an agent CLI that NotesMCP does not support yet.

A runtime is the code that keeps one agent session alive as a child process and passes messages in and answers out. Agents run this way only in `notesmcp --web` mode. For what people see, read [Agent runtimes](../agents/runtimes.md); this page is about the code.

## How runtimes are found

Each runtime is one folder under `src/notesmcp/agent_sessions/runtimes/`:

```text
src/notesmcp/agent_sessions/runtimes/
├── __init__.py
├── _acp.py            shared: Agent Client Protocol agents over stdio
├── _jsonrpc.py        shared: line-based JSON-RPC with idle and cap limits
├── _permissions.py    shared: what each permission mode allows
├── _transports.py     shared: stdio and WebSocket transports
├── claude/            Claude Code over stream-json
│   ├── __init__.py    (empty)
│   ├── spec.py        SPEC = RuntimeSpec(...)
│   └── runtime.py
├── codex/             Codex over its app-server WebSocket
├── hermes/            Hermes Agent over ACP
└── opencode/          OpenCode over its HTTP API and event stream
```

`runtime_registry.py` scans the folders, imports each `<name>/spec.py` and reads its `SPEC`. Folders starting with `_` are shared plumbing and are skipped. The spec's `name` must equal the folder name, or discovery raises `ConfigError`. Only spec modules are imported while finding runtimes; the runtime modules themselves are imported through each spec's `load` when the agent supervisor is built in `--web` mode (`runtime_registry.factories()`). A new runtime is a new folder and nothing else: the Agents page, the API and the permission modes read the registry.

## The contract

Everything a runtime implements is in `src/notesmcp/agent_sessions/runtime.py`, which imports only the standard library so specs stay light.

### RuntimeSpec

| Field | Meaning |
|---|---|
| `name` | The stored runtime name (`managed_agents.runtime`). Must match the folder. |
| `label` | The display name, for example `Hermes Agent`. |
| `program_name` | The program a person installs, as named in the "not installed" message. |
| `program` | A `ProgramSearch`: commands tried in order (program plus extra arguments), then `extra_dirs` searched when the program is not on `PATH`. |
| `load` | A function that imports the runtime module and returns its constructor. |
| `order` | Display order, lower first (default 100). |
| `capabilities` | The optional abilities below. |
| `asks_before_commands` | `False` when the provider runs commands or code without asking this server, so the read-only and edit modes limit only its file edits. The UI says so. Default `True`. |

When the program is missing, `require_program` raises `TurnError("crashed", ...)` with the text from `missing_text()`: "<label> (<program_name>) is not installed on this computer".

### The Runtime protocol

A runtime object is built from a `RuntimeConfig` and must provide:

| Member | Contract |
|---|---|
| `start()` | Start or resume the session. Raise `TurnError("crashed", ...)` if it cannot. |
| `run_turn(text, *, idle_s, cap_s, on_progress=None)` | Send one message and block until the turn ends; return a `TurnResult`. The supervisor calls it in a thread (`asyncio.to_thread`). |
| `stop()` | End the session and kill its whole process tree. |
| `session_ref` | The provider's session id, kept so the next start resumes it. |
| `alive` | Whether the process is running. |
| `pid` | The session's process; its tree's CPU and memory are what the Agents page shows. |

`RuntimeConfig` gives the runtime its working folder (`workdir`), a private state folder (`state_dir`), the permission mode, the MCP endpoint and token for this server (`mcp_url`, `mcp_token`), the model, the session to resume (`session_ref`), whether to fork it (`fork_session`), and an optional argv prefix (`program`) that replaces the installed program. Register this server in the agent's MCP configuration under the name in `MCP_SERVER_NAME` (`notesmcp`), with the token as a Bearer header.

A turn reports what is happening through `on_progress` with `Progress` values: `kind` is `text`, `thinking` or `step`; a step has a `step_id`, a short `label` (build it with `step_label`, never from the tool's raw input or output) and an `outcome` (`running`, `done`, `failed` or `stopped`). A helper agent the runtime starts is a step with `helper=True`, and the helper's own steps name it as `parent`.

`TurnResult` carries the answer `text`, the `session_ref`, `sent_to` (the agents it messaged through this server's `send_message` tool during the turn) and `earlier` (answers to turns the agent ran on its own before this one, posted as messages of their own).

A turn that does not finish raises `TurnError` with one of these kinds:

| Kind | When |
|---|---|
| `idle` | The agent was silent for longer than `idle_s`. |
| `cap` | The turn ran past `cap_s`. |
| `crashed` | The process could not start or exited. |
| `refused` | The provider refused the turn. |
| `limited` | The account hit its usage limit. `limited_error(message)` recognises the usual wording and fills `resume_at` when the message carries it. |
| `stopped` | The person stopped the turn; `partial` holds the answer written so far and the session lives on. |

### Capabilities

A capability is declared in the spec and implemented as a protocol on the runtime object. Declare exactly what you implement: the conformance suite fails if the two differ.

| Capability | Protocol and methods | What it enables |
|---|---|---|
| `RuntimeCapability.INTERRUPT` | `Interruptible.interrupt()` | "Stop this answer" ends the turn but keeps the session; `run_turn` then raises `TurnError("stopped")`. Called from another thread; does nothing between turns. Without it, stopping an answer stops the session. |
| `RuntimeCapability.SWITCH` | `Switchable.models()`, `Switchable.switch(*, permission_mode, model)` | Lists the provider's models and changes mode or model without a restart. Without it, a change restarts the session and resumes it. |
| `RuntimeCapability.ASK` | `AsksPerson.set_asker(asker)` | Offers the "ask" permission mode: a tool call the mode does not settle waits for the person's Allow or Deny. Requires `SWITCH`, so the mode can change live. |
| `RuntimeCapability.FORK` | `Forkable.forks_on_start()` | A new conversation started with "Remembering the last one" begins as a copy of the latest saved session. |

The permission modes are `read-only`, `edit`, `ask` and `full`; a runtime without `ASK` offers the first, second and fourth only. If your agent asks before running a tool, answer it with `decide()` and `answer()` from `runtimes/_permissions.py`, so a mode means the same with every provider. [Agent permissions](../agents/permissions.md) describes the modes for users.

## Shared plumbing

Build on these instead of writing your own process handling:

| Module | Gives you |
|---|---|
| `agent_sessions/process.py` | `ChildProcess`: a child read line by line from threads, so it works under the Selector loop `--web` uses on Windows. Stopping kills the whole tree, and a pid record lets a restarted server reap children of one that died. |
| `runtimes/_jsonrpc.py` | `JsonRpc` over a transport, answering the agent's own requests and enforcing the turn's idle and cap limits. |
| `runtimes/_transports.py` | `StdioTransport` and `WebSocketTransport` for `JsonRpc`. |
| `runtimes/_acp.py` | `AcpRuntime`: a complete runtime for any agent that speaks the Agent Client Protocol over stdio. It implements interrupt, switch and ask. |
| `runtimes/_permissions.py` | The permission decision for each mode. |

A runtime may import only its own folder, `agent_sessions/runtime.py`, `agent_sessions/process.py`, the shared `runtimes/_*.py` modules and `notesmcp.core`. `tests/agent_sessions/test_runtime_folders.py` enforces this.

## Example: an ACP agent

If your agent speaks the Agent Client Protocol, the runtime is two short files, as Hermes Agent's is. Here is one for an agent whose program is `acme-agent`, started as `acme-agent acp`:

```python title="src/notesmcp/agent_sessions/runtimes/acme/spec.py"
"""The Acme agent runtime's manifest (an ACP agent). Imports nothing heavier than the contract."""

from __future__ import annotations

from notesmcp.agent_sessions.runtime import (
    ProgramSearch,
    RuntimeCapability,
    RuntimeFactory,
    RuntimeSpec,
)


def load_acme() -> RuntimeFactory:
    from notesmcp.agent_sessions.runtimes.acme.runtime import AcmeRuntime

    return AcmeRuntime


SPEC = RuntimeSpec(
    order=40,
    name="acme",
    label="Acme Agent",
    program_name="acme-agent",
    program=ProgramSearch(commands=(("acme-agent", ("acp",)),)),
    load=load_acme,
    # AcpRuntime implements all three, so the spec declares all three.
    capabilities=frozenset(
        {RuntimeCapability.INTERRUPT, RuntimeCapability.SWITCH, RuntimeCapability.ASK}
    ),
)

__all__ = ["SPEC"]
```

```python title="src/notesmcp/agent_sessions/runtimes/acme/runtime.py"
"""The Acme agent over the Agent Client Protocol (``acme-agent acp``)."""

from __future__ import annotations

from notesmcp.agent_sessions.runtime import RuntimeConfig
from notesmcp.agent_sessions.runtimes._acp import AcpRuntime
from notesmcp.agent_sessions.runtimes.acme.spec import SPEC


class AcmeRuntime(AcpRuntime):
    """One Acme agent session; see ``_acp.AcpRuntime``."""

    def __init__(self, config: RuntimeConfig) -> None:
        super().__init__(config, SPEC)


__all__ = ["AcmeRuntime"]
```

Add an empty `src/notesmcp/agent_sessions/runtimes/acme/__init__.py`. If the agent runs shell commands or code without asking over ACP, set `asks_before_commands=False` in the spec, as Hermes does.

For an agent with its own protocol, write `runtime.py` against the `Runtime` protocol directly, using `ChildProcess` and, if it speaks JSON-RPC, `JsonRpc`. `claude/runtime.py` (stream-json over stdio) and `codex/runtime.py` (JSON-RPC over a WebSocket the child serves) are worked examples. `opencode/` is one for an agent with an HTTP API: it also shows how to keep the person's own settings and saved permissions from loosening a mode, and how to check that at each start.

## Test it

Every registered runtime runs the shared contract in `tests/agent_sessions/test_runtime_conformance.py` against a fake program, so the suite needs no real agent or account.

1. Add a fake to `tests/agent_sessions/fakes/`. An ACP agent can reuse `fake_acp.py`; another protocol needs its own script that speaks it.
2. Add your runtime to the `FAKES` mapping at the top of `test_runtime_conformance.py`. `test_every_runtime_has_a_fake` fails until you do.
3. Make the fake follow the shared script. Each prompt picks a behaviour:

    | Prompt | The fake must |
    |---|---|
    | anything else | answer `<n>:<text>`, counting turns in one session |
    | `SILENT` | never answer (the runtime raises `idle`) |
    | `CRASH` | exit (the runtime raises `crashed`) |
    | `ERROR` | refuse (the runtime raises `refused`) |
    | `SEND:<prefix>` | report a `send_message` call to that agent |
    | `STREAM` | stream text and steps |
    | `SLOW` | with `INTERRUPT`: stream until `interrupt()` stops it |
    | `MODEL` | with `SWITCH`: answer with the model in use (the fake offers two; the second ends in `two`) |
    | `RUN:<command>` | with `ASK`: ask before running it and answer `ran` or `refused` |

The suite checks that turns share one session, that text and steps stream, that `sent_to` is reported, that each failure raises the right `TurnError` kind, that `stop()` ends the process, that a missing program is named, that the spec declares exactly the capabilities the runtime implements, and the interrupt, switch and ask behaviour for runtimes that declare them.

`tests/agent_sessions/test_runtime_folders.py` checks the folder rules: every folder is a registered runtime, the folder's `__init__.py` is empty, `spec.py` imports nothing heavier than the contract, a runtime imports only its folder and the shared plumbing, and discovery loads no runtime module.

To try the real programs on your own computer, `scripts/agent_sessions_live.py` starts a throwaway server and lets pairs of agents talk through chats. It is a manual check, not a test, and it uses your signed-in accounts.

After an OpenCode update, run `uv run python scripts/opencode_isolation_check.py`. It drives the installed OpenCode with a scripted model, so it needs no account and costs nothing, and checks that planted settings, plugins, MCP servers and saved permissions cannot let a read-only agent run a command.
