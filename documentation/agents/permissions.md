# Permissions and asks

Every agent has a permission mode that decides what it may do on the server's computer: read files, edit files, or run anything. This page explains the four modes, how "Ask me" puts a tool call to you in the chat, how each runtime applies the modes, and who may change them. Read it before you give an agent a folder you care about.

!!! danger "An agent runs as you"
    The runtime's process runs under the same user account as `notesmcp --web`. With **Full access** it can run any command on the server's computer and read any file that account can. Give it only for a folder you trust it with.

## The four modes

| Mode (as shown) | Stored as | What the agent may do without asking |
|---|---|---|
| **Read only** | `read-only` | Read files in its working folder and answer. It changes nothing in the folder. |
| **Can edit files** | `edit` | Read and edit files in its working folder, but not the folder's agent or git settings. |
| **Ask me** | `ask` | Read files in its working folder. Anything else is put to you in the conversation. No answer in 30 minutes means no. |
| **Full access** | `full` | Run any command on the server's computer, without asking. |

A new agent starts in **Read only** unless you pick another mode. **Ask me** is offered only for a runtime that can ask (see [Runtimes](runtimes.md#capabilities)).

NotesMCP's own MCP tools are always allowed in every mode: that is how the agent reads and changes your items and talks to you and other agents. What those tools may touch is decided by the agent's key (its projects) and your review rules, not by this mode.

## How a tool call is decided

For Claude Code, Hermes Agent and OpenCode, the runtime passes each tool call it would otherwise ask a person about to NotesMCP, which answers it from the agent's mode. The same rules apply to every such runtime, and a mode change applies from the next tool call.

1. **Full access**, or one of NotesMCP's own tools: allowed.
2. A call is a **read**, an **edit**, or **something else** (running a command, for example).
3. A call is **inside the folder** only when every path it names is inside the agent's working folder. A call whose paths cannot be told is treated as outside the folder.
4. An edit to the folder's agent or git configuration counts as **something else**, not an edit. That covers a top-level `.claude`, `.codex`, `.hermes`, `.opencode` or `.git` folder and an `.mcp.json`, `opencode.json` or `opencode.jsonc` file. An edit there could give the agent commands its mode refuses (an allow rule, a hook, an MCP server, a git hook) the next time it starts.

Then:

| | Read inside the folder | Edit inside the folder | Read or edit outside the folder | Something else |
|---|---|---|---|---|
| **Read only** | Allowed | Refused | Refused | Refused |
| **Can edit files** | Allowed | Allowed | Refused | Refused |
| **Ask me** | Allowed | Asks you | Asks you | Asks you |
| **Full access** | Allowed | Allowed | Allowed | Allowed |

A refused call is answered with "This agent's permissions do not allow this tool. Do without it.", so the agent carries on without it.

## Ask me

In **Ask me**, a tool call the mode does not settle stops the agent and waits in the chat:

1. The agent's answer in progress shows a card: "*Name* asks to: *what it would do*", for example "Run npm test" or "Edit src/app.py", with the full command or the paths below it when the label does not say it all. A call from a helper agent names the helper. The card never cuts a command short: when the text it would show is over 8000 characters, the call is refused and the agent is told to do it in smaller parts. For an edit the card shows the files, not the new content.
2. Select **Allow** to let it run, or **Deny** to refuse it. The agent is told "The person denied this tool call in the chat. Do without it."
3. The agent continues its answer.

You do not have to keep the chat open:

- The waiting call shows on the conversation's row ("*Name* asks to: ..."), in the count on the **Agents** menu item, and as a toast with **Open** on other pages (or a desktop notification when the tab is hidden and the browser allows notifications).
- The phone app can answer it too.

A waiting call is refused, and the agent told why, when:

| What happens | What the agent is told |
|---|---|
| 30 minutes pass with no answer | "The person did not answer within 30 minutes, so this tool call was refused." |
| You change the agent's permissions while it waits | "The person changed your permissions while this tool call waited, so it was refused. Ask again if you still need it." |
| The agent is stopped while it waits | "The agent was stopped while this tool call waited, so it was refused." |

Selecting **Stop this answer** also refuses it. Time spent waiting for your answer does not count toward the turn's longest-answer limit (see [Time limits](index.md#time-limits-for-one-answer)).

## How each runtime applies the modes

=== "Claude Code"

    NotesMCP answers every tool call Claude Code asks about, using the rules above. All four modes are available, and a mode change applies to the next tool call without a restart.

    To keep the mode in charge, NotesMCP starts Claude Code without your user, project or local settings files, with hooks turned off, and with only NotesMCP's MCP server (`--strict-mcp-config`). Allow rules or hooks in those files would otherwise let tools run that the mode never sees.

=== "Codex"

    Codex does not ask NotesMCP before a tool call. NotesMCP passes the mode to Codex's own sandbox and tells Codex never to ask for approval:

    | Mode | Codex sandbox |
    |---|---|
    | **Read only** | `read-only` |
    | **Can edit files** | `workspace-write` |
    | **Full access** | `danger-full-access` |

    Codex runs commands in every mode; the sandbox limits what they may do, and what each sandbox allows is decided by Codex. Because it runs commands without asking, a Codex agent can be added only from the server's computer, or by a person signed in to the web dashboard after a warning. **Ask me** is not available. Changing the mode restarts the agent, resuming its session.

=== "Hermes Agent"

    Hermes Agent asks NotesMCP only before file edits. Its code and terminal tools run without asking, whatever the mode. So:

    - **Read only** and **Can edit files** limit only its file edits.
    - **Ask me** asks you only before file edits.
    - It can run commands in every mode.

    The web dashboard says this under **Read only** and **Can edit files** for a Hermes Agent agent ("Hermes Agent runs commands and code without asking, so this does not stop it from running them."). Because it can always run commands, a Hermes Agent agent can be added only from the server's computer, or by a person signed in to the web dashboard after a warning.

=== "OpenCode"

    NotesMCP makes OpenCode ask before its tools act and answers with the rules above. All four modes are available, and a mode change applies to the next tool call; into or out of **Full access** it also restarts OpenCode at the next message, which keeps the conversation.

    An OpenCode agent can run commands only with **Full access**. OpenCode does not ask about some commands that write files, so in the other modes, **Ask me** included, it has no command tool at all.

    To keep the mode in charge, each conversation runs its own OpenCode server with its own settings and data folders. It does not load your or the project's OpenCode config, custom agents, plugins, skills or MCP servers, and it does not see permissions you saved with "always". Each time a session starts, NotesMCP checks that no other settings were loaded (an administrator's file, for example) that edits would be asked about, and that commands are off outside **Full access**. If a check fails, the agent does not start and says why.

    Tools that would run without asking or outlive the answer are off in every mode: running code (`execute`), helper agents (`subagent`) and questions in a terminal (`question`). A call to a file outside the folder asks twice in **Ask me**: once for the folder, once for the file.

## Change an agent's permissions

On the server's computer, open the chat with the agent. Under the message box, the first chip shows its mode.

1. Select the chip. Each mode is listed with what it allows.
2. Pick a mode. For **Full access**, confirm in "Give *name* full access?" with **Give full access**, or keep the current mode.

The toast reads "Permissions changed for *name*: *mode*". With Claude Code, Hermes Agent and OpenCode the new mode applies from the next tool call, in the same session. With Codex, or while a runtime cannot switch live, the menu says "Changing it restarts *name*; it keeps its session."

## Who may grant what

| | From the server's computer | From another device or the phone |
|---|---|---|
| Add an agent with Read only, Can edit files or Ask me | Yes | Yes (Codex or Hermes Agent only when signed in to the web dashboard, after the same warning and tick as Full access) |
| Add an agent with Full access | Yes, after ticking **I trust it to run any command on this computer** | Signed in to the web dashboard: yes, after a warning and ticking **I trust it to run any command on the server's computer**. With an API key, the phone app included: no |
| Change an agent's mode | Yes | No |
| Stop an answer, stop or delete an agent | Yes | Yes |

Changing what an existing agent may do is kept to the server's computer, while anything that takes power away works from anywhere. Because a signed-in person can add a Full access agent from any device, your dashboard password protects the whole computer: use a strong one and turn on sign-in codes. See [Security checklist](../deploy/security.md) for exposing the server beyond your computer.
