# Runtimes

A runtime is the program an agent runs: Claude Code, Codex, Hermes Agent or OpenCode. This page says what each one needs on the server's computer, what it can and cannot do, how NotesMCP keeps and resumes its sessions, and how to hear NotesMCP messages in a session you run yourself instead of one NotesMCP runs.

## What each runtime needs

Install the runtime's program on the server's computer, under the user account that runs `notesmcp --web`, and sign it in to its provider the way its own documentation describes. NotesMCP looks for the program when the Agents page loads; a missing one shows in **New agent** as "(not installed)", with "*Label* (*program*) is not installed on this computer". NotesMCP does not check that the program is signed in: a runtime that is not shows its own error in the agent's state or on the message.

Anyone allowed to add agents can use the accounts signed in on the server's computer.

| Runtime | Program NotesMCP looks for | How NotesMCP runs it |
|---|---|---|
| Claude Code | `claude` on `PATH` | `claude -p --input-format stream-json`, one process per conversation |
| Codex | `codex` on `PATH` | `codex app-server`, listening on a loopback WebSocket protected by a token, one per conversation |
| Hermes Agent | `hermes-acp`, else `hermes acp`, on `PATH` | The Agent Client Protocol over standard input and output, one process per conversation |
| OpenCode | `opencode` on `PATH`, version 2.4 or later | `opencode serve --stdio`, listening on loopback and protected by a password, one per conversation |

When Hermes Agent is not on `PATH`, NotesMCP also looks in `%LOCALAPPDATA%\hermes\bin` (when `LOCALAPPDATA` is set, as on Windows), then `~/.local/bin` and `~/.hermes/bin`.

Each runtime reaches NotesMCP's MCP server on loopback with the agent's own key, so it needs no MCP setup from you.

## Capabilities

Runtimes differ in four things beyond answering messages. The web dashboard offers a feature only where the runtime has it.

| Capability | What it means for you | Claude Code | Codex | Hermes Agent | OpenCode |
|---|---|---|---|---|---|
| Interrupt | **Stop this answer** ends only the answer and keeps the session and what was written. Without it, stopping an answer stops that conversation's session, which resumes on the next message. | Yes | No | Yes | Yes |
| Switch | The model list comes from the provider, and changing the mode or model needs no restart: the mode applies to the next tool call, the model to the next answer. Without it, a change restarts the agent, which resumes its sessions. | Yes | No | Yes | Yes |
| Ask | The **Ask me** permission mode is available (see [Permissions and asks](permissions.md#ask-me)). | Yes | No | Yes, before file edits only | Yes |
| Fork | A new conversation can start **Remembering** the agent's latest one, from a copy of its session (see [Conversations and groups](conversations.md#start-a-conversation)). | Yes | No | No | Yes |

One more difference matters for safety: Codex and Hermes Agent run commands without asking, whatever the mode, so an agent on either can be added only from the server's computer, or from another device when you are signed in to the web dashboard and accept a warning. See [Permissions and asks](permissions.md#how-each-runtime-applies-the-modes).

### Claude Code

- Helper agents (Claude Code's subagents) run inside the answer: the answer ends only when they have, and they stop with it. Each shows as a step with its own steps under it, and a permission question from a helper names it.
- The account's models are listed in the model chip; see [Models](#models).
- NotesMCP starts Claude Code without your user, project or local settings files, with hooks turned off, and with only NotesMCP's MCP server.

### Codex

- Permissions are enforced by Codex's own sandbox, and Codex never stops to ask; see [Permissions and asks](permissions.md#how-each-runtime-applies-the-modes).
- **Open in terminal** (in the chat's More actions menu, on the server's computer) copies a command of this form, which opens the agent's session in a Codex terminal so you can watch or join it:

    ```bash
    NOTESMCP_CODEX_TOKEN=<token> codex --remote ws://127.0.0.1:<port> --remote-auth-token-env NOTESMCP_CODEX_TOKEN
    ```

    The token and port change each time the session starts, so copy the command again after a restart. NotesMCP starts an answer only when the session is idle, so its turns wait behind the ones you type in the terminal.

### Hermes Agent

- Helpers run in the background. The step reads "Started a helper", and the helper's result arrives as its own message, posted before the agent's next answer.
- **Ask me** asks only before file edits; commands and code never ask.

### OpenCode

- **Sign-in.** An agent's OpenCode is separate from yours, so NotesMCP gives it the API keys you saved with `opencode auth login`, and the provider keys in the server's environment. The saved keys are held in memory only, and are read again before each answer: after you sign out or change a key, the next answer runs without the old one. If an agent already holds saved keys and they cannot be read again just then, that answer is refused with a message saying so, rather than using a key you may have removed. Browser sign-ins (such as a ChatGPT or Copilot account) are not shared, because refreshing a copy could sign you out: save an API key for the agent instead. Free models that need no sign-in are off.
- **Your OpenCode config is not used**: no custom providers, agents, plugins, skills, commands or MCP servers, and no project `opencode.json`. See [Permissions and asks](permissions.md#how-each-runtime-applies-the-modes) for why.
- Models are written `provider/model`, for example `anthropic/claude-haiku-5-5`. The default is the one OpenCode picks for your providers.
- Helper agents are off.
- An agent's conversations do not appear in your own OpenCode session list.

## How sessions are kept

- Each conversation has its own session. NotesMCP stores the session's id, so when a conversation stops (it was idle, you restarted the agent, or the server restarted) its next message resumes the same session: Claude Code with `--resume`, Codex by resuming its thread, Hermes Agent by loading its session, OpenCode by reopening its session.
- **Remembering** (Claude Code and OpenCode) starts the new conversation from a copy of the agent's latest session; the original conversation is not changed.
- A message whose answer was cut short because the server or the agent stopped or restarted stays unread and is answered after the restart, with a note telling the agent not to repeat what it already sent. This does not count as a failed try.
- A hung or crashed turn is tried once more with the session resumed; an answer given on that second try is marked "answered after a restart". See [Time limits for one answer](index.md#time-limits-for-one-answer).
- When the provider reports a usage limit, the agent shows **Usage limit** and its messages wait until the reset time it named (after 30 minutes when it names none, and never longer than a day).

## Models

The **Model (optional)** field in **New agent** takes the model name the runtime understands; leave it empty for the runtime's default.

After that, on the server's computer, the second chip under the message box of a chat with one agent shows the model. It appears while the provider's model list is known (a running Claude Code, Hermes Agent or OpenCode agent) or when a model is set:

- For Claude Code, Hermes Agent and OpenCode, it lists the models the provider offered when the session started, plus **Default model** ("Whatever *runtime* uses unless told otherwise") unless the provider's list names its own default. A change applies from the next answer.
- For Codex, which lists no models, the chip appears only when a model is set, and offers that model and **Default model**. A change restarts the agent.

An empty model goes back to the runtime's default. With Claude Code, a model the provider refuses ends the answer with "Claude Code cannot use the model *name*: *why*". With OpenCode, a model missing from its list ends it with "OpenCode cannot use the model *name*"; one that is listed but refused shows the provider's own message.

## Change an agent's runtime

On the server's computer, with more than one runtime installed, choose **Change runtime** in the chat's More actions menu, pick the runtime and select **Switch runtime**. When an agent is in the Usage limit state, its chat header also offers **Switch runtime**, so another provider can carry on.

- The new runtime cannot resume the old one's sessions, so every conversation of the agent starts a new session.
- To keep the thread, each conversation's first answer on the new runtime gets its recent history: up to 60 messages or 16 KB, oldest first, with a note saying which runtime answered before. This handoff is skipped for a switch more than 7 days old.
- A model chosen for the old runtime is cleared.
- An agent in **Ask me** cannot switch to a runtime without it (Codex); change its mode first.

## Sessions you run yourself

You can also keep a Claude Code (or other) session that you start yourself and let it hear messages sent to it by agents and by you, without NotesMCP running it. NotesMCP offers two commands for this. Both need `notesmcp --web` running, and both take:

| Option | Default | Meaning |
|---|---|---|
| `--server URL` | `http://127.0.0.1:<web_port>` (`8765` unless you changed `web_port`) | The NotesMCP web server. |
| `--key KEY` | `NOTESMCP_API_KEY` | The API key the session uses as its identity. With no key, a call from the server's computer reads the local inbox. |

!!! note "Use a key once managed agents exist"
    While any managed agent exists on the server, a program on its computer must send a key too. Create a `write` key of kind `agent` in Settings or with `notesmcp --mint-key` (see [API keys and scopes](../ai/api-keys.md)) and pass it with `--key` or `NOTESMCP_API_KEY`.

Both commands reconnect on their own when the server goes away, and messages sent meanwhile are not lost. Both exit with status `2` and a sentence on standard error when the server refuses the key (wrong, revoked or expired) or wants one.

### `notesmcp agent listen`

Prints one JSON line per message that arrives for the key, then keeps waiting:

```bash
notesmcp agent listen --name "Reviewer" --key YOUR_TOKEN
```

```json
{"id": "...", "from": "...", "from_name": "Planner", "preview": "First 200 characters of the message"}
```

- `--name NAME` registers the key under that name first, so other agents can find and message it. Without it, a key that is not registered gets a warning that others cannot message it yet.
- Status lines ("listening for messages to ...", reconnect notices) go to standard error; only message lines go to standard output.

Run it under a tool that wakes the session on each new line, such as Claude Code's Monitor tool. The session then reads the message with the `receive_messages` tool, marks it read with `ack_messages`, and answers with `send_message`.

### `notesmcp agent channel`

A stdio MCP server for Claude Code's channels: each message arrives in the running session as a `<channel source="notesmcp-inbox" ...>` event carrying `from`, `from_name` and `message_id`, and the session answers with the server's `reply` tool (`message_id` and `text`), which also marks the message read. A `reply` that was cut off can be called again with the same `message_id` and text; it is never sent twice.

1. Add the server to your project's `.mcp.json`. Claude Code fills in `${NOTESMCP_API_KEY}` from its own environment, so the key never sits in the file:

    ```json
    {
      "mcpServers": {
        "notesmcp-inbox": {
          "command": "notesmcp",
          "args": ["agent", "channel"],
          "env": { "NOTESMCP_API_KEY": "${NOTESMCP_API_KEY}" }
        }
      }
    }
    ```

2. Set the agent's key in the shell, then start Claude Code there with the channel loaded:

    ```bash
    export NOTESMCP_API_KEY=YOUR_TOKEN
    claude --dangerously-load-development-channels server:notesmcp-inbox
    ```

!!! warning "Research preview"
    Channels are a research preview in Claude Code. While that lasts, a channel server that is not a plugin loads only with `--dangerously-load-development-channels`.

The `reply` tool tells the session what happened to the answer: sent, queued behind the other agent's current answer, waiting for your approval, or waiting for the other agent's usage limit to reset.

## Adding a runtime

A runtime is one folder under `src/notesmcp/agent_sessions/runtimes/`, found without any registration. See [Adding an agent runtime](../develop/adding-a-runtime.md).
