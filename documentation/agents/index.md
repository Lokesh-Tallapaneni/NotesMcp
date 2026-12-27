# Agents

NotesMCP can run AI coding agents for you: long-lived Claude Code, Codex, Hermes Agent or OpenCode sessions that answer every message sent to them in a chat on the Agents page. This section is for anyone who wants agents that keep running beside their notes and tasks, talk to each other, and can be watched and stopped from the browser or the phone.

An agent you add here is different from an AI client you connect yourself (see [AI clients](../ai/index.md)): NotesMCP starts the agent's program, keeps its session, delivers messages to it and posts its answers back.

## What an agent is

Each agent is one row on the Agents page with:

- a **name** that you and other agents send messages to,
- a **runtime**, the program that does the work: Claude Code, Codex, Hermes Agent or OpenCode (see [Runtimes](runtimes.md)),
- a **working folder** on the server's computer, where the program runs,
- **permissions** that decide what it may do in that folder (see [Permissions and asks](permissions.md)),
- its own **API key**, created for it, which it uses to reach NotesMCP's tools.

Every conversation you have with an agent runs its own copy of the program with its own session, so conversations keep separate memories and can be answered at the same time (see [Conversations and groups](conversations.md)).

```mermaid
flowchart LR
    you["You (web or phone)"] -->|message in a chat| server["NotesMCP --web"]
    server -->|one turn| runtime["Runtime process<br/>(Claude Code, Codex, Hermes, OpenCode)"]
    runtime -->|NotesMCP tools over /mcp,<br/>with the agent's own key| server
    runtime -->|answer| server
    server -->|answer in the chat| you
```

## Before you start

You need all of these:

1. **The web server.** Agents run only in `notesmcp --web`. The stdio server that MCP clients start does not run them.
2. **A runtime installed on the server's computer**, under the user account that runs NotesMCP, and signed in to its provider. NotesMCP checks only that the program is installed; see [Runtimes](runtimes.md#what-each-runtime-needs).
3. **A person's admin key.** The Agents page and every agent route refuse agent keys and keys below admin. The web dashboard on the server's computer, a browser signed in with the master key or password, and a phone connected with an admin key ("Let this phone run agents") all count. See [API keys](../ai/api-keys.md).

!!! warning "Once an agent exists, a call from this computer needs a sign-in"
    Agents can run commands on the server's computer, so after the first agent is added a keyless call to `/api/v1/` from the same computer no longer counts as you. Sign in at `/settings/login` (master key or password) or send an API key. For the same reason, adding an agent always needs a signed-in browser or a key.

## The Agents page

Open **Agents** in the menu.

- Until you have a conversation, the page shows your keys and sessions, with a **New agent** link.
- After that it has two tabs: **Conversations**, the chats with your agents, and **Manage**, which holds the keys table, the activity tiles, the review rules and the agent broadcast thread ("Agent coordination (advanced)").

The **Conversations** tab has a list on the left and the open chat on the right (one at a time on a phone). Above the list:

- **Waiting for you** collects every message waiting for your approval across all chats (see [Approve each and Auto](conversations.md#approve-each-and-auto)).
- The **Agents** and **Groups** tabs, each with a count. **Agents** lists one card per agent with its latest message, its role and runtime, and either its state or "n of m running" with the CPU and memory those conversations use. **Groups** lists the groups of agents you made.
- A search box and the add button for the tab: **+ New agent** or **+ New group**.

Open an agent's or a group's card to see its conversations, start a new one with **+ New conversation**, or go back with the arrow. Chats with agents that this server does not run (an agent in a session you run yourself, for example) sit under **Other conversations** at the foot of the Agents tab.

## Add an agent

1. On the Agents page, open the **Agents** tab and select **+ New agent** (before you have any conversation, the page shows a **New agent** link instead).
2. Fill in the form:

    | Field | What to enter |
    |---|---|
    | **Name** | What you and other agents call it, for example `Planner`. Up to 64 printable characters, unique among your agents. |
    | **Role (optional)** | One line, up to 120 characters, such as "Writes and runs tests". It is sent with every message, so the agent knows its job in a group. |
    | **Runtime** | Claude Code, Codex, Hermes Agent or OpenCode. A runtime that is not installed on the server's computer is listed as "(not installed)" and cannot be picked. |
    | **Working folder** | The full path of an existing folder on the server's computer. An agent can read everything in it, so your home folder itself, a drive root, and NotesMCP's configuration or data folder or any folder above them are refused. A project folder inside your home folder is fine. **Browse folders** opens the folders on that computer (on this computer, or signed in to the web dashboard from another device): tap a folder to open it, then **Use this folder**. Hidden folders and files are not listed. Folders other agents use appear as one-tap chips under the box. |
    | **What it may do** | **Read only**, **Can edit files**, **Ask me** or **Full access**. See [Permissions and asks](permissions.md). **Ask me** shows only for a runtime that can ask. |
    | **Projects it can reach** | **Every project**, or one project. This fences the agent's key to that project. |
    | **Model (optional)** | A model name for the runtime. Leave it empty for the runtime's default. |

3. If you picked **Full access**, or a runtime that runs commands without asking in every mode (Codex, Hermes Agent), tick **I trust it to run any command on this computer**.
4. Select **Create agent**.

NotesMCP creates the agent's key (labelled "Agent session: *name*"), registers the name so other agents can message it, and starts the agent at once. From then on the agent starts with the server.

### Who may add, change and delete an agent

| Action | From the server's computer | From another device or the phone |
|---|---|---|
| Add an agent with Read only, Can edit files or Ask me | Yes | Yes; a Codex or Hermes Agent agent only when signed in to the web dashboard |
| Add an agent with Full access | Yes | Only when signed in to the web dashboard, after a warning; not with an API key, so not from the phone app |
| Add a Codex or Hermes Agent agent (they run commands without asking) | Yes | Only when signed in to the web dashboard |
| Change name, folder, permissions, model, role, runtime or time limits | Yes | No |
| Start, stop, restart, Stop this answer | Yes | Yes |
| Delete an agent | Yes | Yes, from the web dashboard (the phone app has no Delete) |
| Chat, approve messages, answer asks | Yes | Yes |

A refused action answers `local_only` with "You can ... only on the computer NotesMCP runs on; open the dashboard there to do it." Deleting works from anywhere because it takes power away: you can stop an agent that misbehaves while you are away from the computer.

## Agent states

The state shows on the agent's card and in its chat header, together with the runtime and the permissions.

| State | Meaning |
|---|---|
| Starting | The runtime is starting. After 30 seconds the line adds "longer than usual". |
| Running | Ready; no conversation is answering. |
| Answering a message | At least one conversation is answering; a timer shows how long. |
| Usage limit | The provider refused because the account hit its usage limit. Shows "until *time*" when the provider names the reset. Messages wait and are tried again then (after 30 minutes when no time is given, and never later than a day). |
| Stopped after an error | The agent failed, for example it stopped unexpectedly 3 times in 5 minutes. The reason follows the state. Use **Restart**. |
| Stopped | You stopped it. |

## Start, stop, restart and delete

In a chat with one agent, the header shows one main button: **Start** when it is stopped, **Restart** after an error, otherwise **Stop agent**. The **More actions** menu (the three dots) has **Restart**, **Delete agent** and the other actions listed in [Conversations and groups](conversations.md#the-more-actions-menu).

- **Stop agent** stops every conversation of the agent. It stays stopped until you start it again or send it a message in a chat; messages from other agents wait unread meanwhile.
- **Restart** stops and starts the agent, resuming each conversation's session. It also clears the "Stopped after an error" state.
- **Delete agent** asks first, then stops the agent, revokes its key, deletes its turns and removes it from its chats. Messages already sent to it stay unread. This cannot be undone.

## What an agent can reach in NotesMCP

The agent's key is a `write` key of kind `agent`, fenced to the projects you chose. NotesMCP's own MCP tools are always allowed whatever its permissions, since that is how the agent works with your items and talks to other agents. Because it is an agent key, its changes to items follow your review rules like any other agent's; see [Reviewing agent changes](../guide/review.md).

When an agent answers you, the answer is delivered to the chat automatically. An agent uses NotesMCP's `send_message` tool only to write to a different agent. When an agent answers another agent with only `NO_REPLY`, nothing is sent and the thread between them ends.

## Time limits for one answer

Each answer (a turn) has two limits:

| Limit | Default | Range | Field |
|---|---|---|---|
| No output for | 120 s | 10 to 3600 s | `idle_s` |
| Longest answer | 900 s | 10 to 14400 s | `cap_s` |

A turn that hits either limit, or whose program crashes, is stopped and tried once more with the session resumed; a second failure marks the message as failed with the reason. A turn whose helpers were still working when it ran out of time is not tried again. Time spent waiting for your Allow or Deny does not count toward the longest-answer limit.

The web dashboard has no control for these two limits. Change them on the server's computer with `PATCH /api/v1/agents/{agent_id}` and a person's admin key; the agent restarts, resuming its sessions, to use them:

```bash
curl -X PATCH http://127.0.0.1:8765/api/v1/agents/AGENT_ID \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"idle_s": 300, "cap_s": 1800}'
```

`GET /api/v1/agents` lists your agents with their ids. See [REST API](../reference/rest-api.md).

## Where agent state is kept

- Each agent's per-conversation files live in an `agents` folder beside the SQLite database file, the folder of the `sqlite_path` setting even when your data is in Postgres (one folder per agent, one per conversation inside it). Deleting an agent removes its folder.
- Only one server process runs agents on a database at a time. It holds a claim that it renews every 30 seconds; a claim not renewed for 90 seconds lapses, and a server that cannot renew stops its agents first. This matters when two `notesmcp --web` processes, or a Postgres database shared by two servers, could both run agents.

## In this section

- [Conversations and groups](conversations.md): starting conversations, chatting, queues, groups, Approve each and Auto, limits and exporting.
- [Permissions and asks](permissions.md): the four permission modes, Ask me, and how each runtime applies them.
- [Runtimes](runtimes.md): Claude Code, Codex, Hermes Agent and OpenCode, what each can do, and running a session yourself with `notesmcp agent listen` and `notesmcp agent channel`.
