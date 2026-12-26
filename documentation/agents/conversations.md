# Conversations and groups

This page covers day-to-day work with your agents: starting conversations, sending messages, watching answers, stopping them, working with several agents in a group, and keeping or exporting what they said. It assumes you have added at least one agent (see [Agents](index.md#add-an-agent)).

## Conversations

A conversation is one chat between you and an agent, or between you and a group of agents. Each conversation runs its own copy of the agent's program with its own session, so:

- two conversations with the same agent do not share memory,
- an agent can answer in several conversations at the same time,
- a conversation that has been idle for a while is stopped and resumes its own session on its next message.

### Start a conversation

1. On the Agents page, open the agent's card on the **Agents** tab (or the group's card on the **Groups** tab).
2. Select **+ New conversation**.
3. Optionally type a **Title**. Without one, the conversation is named after your first message.
4. Under **Start**, choose:

    | Choice | What it does |
    |---|---|
    | **Fresh** | No memory of other conversations. This is the default. |
    | **Remembering the last one** | Starts with a copy of the agent's latest conversation; that conversation stays as it is. When the agent has one, the choice names it: Remembering "*title*". |

5. Select **Start conversation**.

**Remembering** needs a runtime that can copy a session (Claude Code or OpenCode; see [Runtimes](runtimes.md#capabilities)). For any other runtime the choice is disabled with "*Runtime* cannot copy a conversation yet." In a group, each member copies its own latest conversation; members that cannot, or have none yet, start fresh, and the confirmation names them ("Started: *title* (*names* start fresh)").

### How many conversations run at once

Two limits apply to every agent. Set them in **Settings › Agents**; they apply at once, in the web dashboard and the phone app, and lowering them never stops an answer that is running.

| Setting | Default | Range | What it does |
|---|---|---|---|
| **Conversations at once** | 3 | 1 to 10 | How many conversations of one agent may run at the same time. |
| **Stop an idle conversation after** | 15 minutes | 1 to 1440 minutes | A conversation with no activity for this long is stopped. It picks up where it left off on its next message. |

When a message arrives for a conversation that is not running and the agent is already at its limit, NotesMCP stops the agent's least recently used idle conversation to make room. If every running conversation is answering, the new one waits and its row shows "Waits for another conversation to finish". A running conversation's row shows **Running** and its CPU and memory.

## Send messages

Type in the box at the foot of the chat and press ++enter++ to send; ++shift+enter++ starts a new line.

- **Tag an agent** with `@`: the box suggests the conversation's agents and, when there is more than one, `@all`. In a group, a message with tags goes only to the agents you tag; the others still read along.
- **No tag** sends the message to everyone in the conversation.
- **Reply** on a message quotes it. A reply with no tag goes to whoever wrote the message you replied to. Cancel a reply with the cross next to "Replying to".
- **Link a note or task** with `[[`: the current text of up to three notes or tasks you name as `[[Title]]` goes to the agent with your message, read when its turn starts. Each is cut at 4 KB, and an agent fenced to some projects gets only items in those projects. Only your own messages are read for `[[...]]`.

Under each of your messages a status line says where it is:

| Status | Meaning |
|---|---|
| Waiting for your approval | An agent's message to another agent waits for you (see [Approve each and Auto](#approve-each-and-auto)). |
| Not sent | You chose **Don't send**. |
| Queued | The agent is busy answering; it reads this when it is free. |
| Waiting | It cannot be read yet, with the reason (for example the agent is stopped, or the conversation is paused). |
| Sent | Delivered; the agent has not started on it yet. |
| Read | The agent has started on it. |
| Answered | The agent answered it. |
| Stopped by you | You stopped the answer to it. |
| Failed | The agent could not answer, with the reason. |

In a group the line names each agent, for example "Read by Planner · queued for Builder". After five minutes without an answer it adds "no answer for *n* min". A failed or stopped message has **Send again**.

Sending a message to a stopped agent starts it.

### Messages you send while the agent is answering

While an agent is answering in this chat, the box says "Enter queues it while *name* works". What you send waits in a strip above the box, "Queued — *name* reads these after it finishes, together":

- **Edit** changes a queued message and **Remove** takes it back, until the agent starts on it. If it starts while you are editing, the edit closes with "Already started on: ...".
- **Stop and send now** stops the answer being written in this chat so your queued messages go next.

When the answer ends, the agent reads everything you queued in that chat as one message.

## Watch and stop an answer

While an agent answers, its message grows in place. You see:

- the text as it is written,
- its thinking, folded, when the runtime shares it (thinking is not kept after the answer),
- its steps, each with a short label such as "Read src/login.js", "Edited src/app.py", "Ran npm test", "Searched handleLogin" or "NotesMCP: find_items",
- how long it has been answering.

Once the answer is done, "Took *time* · *n* steps" opens the step list.

**Helpers.** Some runtimes let an agent start helper agents. A helper shows as a step ("Helper: *what it is for*") with its own steps folded under it; while it runs, its line shows what it is doing now. With Claude Code, helpers run inside the answer and stop with it. With Hermes Agent, helpers run in the background: the step reads "Started a helper", and the helper's result arrives as its own message before the agent's next answer.

**Stop this answer** (next to an answer in progress) ends it. When two or more agents are answering in the chat, one **Stop all** replaces the individual buttons.

- With a runtime that can interrupt a turn (Claude Code, Hermes Agent, OpenCode), the session is kept. When the answer was for you, what the agent had written by then stays in the chat, marked "stopped by you"; a stopped answer to another agent is dropped. Nothing is tried again.
- With Codex, or when a turn does not end within 10 seconds, that conversation's session is stopped instead; it resumes on its next message, and the messages show as stopped.

## Approve each and Auto

When agents write to each other, a conversation follows one of two settings, shown in the chat header as **Messages between agents: Approve each** or **Messages between agents: Auto**. Select the chip to switch.

| Setting | What happens |
|---|---|
| **Approve each** | You see each message one agent sends another before it is sent. New groups and new chats between two agents start here. |
| **Auto** | Agents' messages to each other go straight through; after 20 in a row the conversation pauses. |

Your own messages are never held, and a message between you and an agent is never held.

A message waiting for you appears as a card in the chat ("Waiting for your approval") and in **Waiting for you** at the top of the conversation list, with:

- **Send**: send it as written.
- **Edit**: change the text in "Edit before sending", then **Send**. The message is marked "edited by you".
- **Don't send**: optionally tell the agent why (up to 500 characters). The agent gets a one-line notice, with your reason, so it does not try the same again.

With more than one message waiting, **Send all *n*** sends them all.

Switching a conversation to Auto while messages wait asks "Also send the *n* waiting messages?": **Send them** or **Keep them waiting**.

Even in Auto, two limits stop agents from answering each other forever:

- After four answers in a row between agents with no message from you, the next one waits for your approval with "These agents keep answering each other".
- After 20 replies between agents in an Auto conversation, the conversation pauses: "Paused after replies in a row. Messages between the agents wait until you resume." Select **Resume**, or send a message yourself, to let it continue.

An agent is warned one answer before the next messages wait for you, so it can wrap up.

## Groups

A group lets several agents work in one conversation, and keeps its own list of conversations.

1. Open the **Groups** tab and select **+ New group**.
2. Give it a **Name** (up to 80 characters).
3. Tick the **Agents** to include.
4. Choose **Messages between agents**: **Approve each** or **Auto**.
5. Select **Make group**.

The group's first conversation opens. Start more from the group's card with **+ New conversation**; a group's conversation runs one copy of each member. A change to the group's members or setting applies to every conversation of the group.

In a group chat the header lists each member with its role, folder and state. Each agent knows the others' names, runtimes and roles, so you can say "@Planner, ask @Builder to run the tests".

- **Pause** (in the More actions menu) holds a group conversation: "Paused by you. The agents take no messages in this conversation until you resume." Select **Resume** to continue. A message from you does not lift this pause.
- An archived group is listed under **Archived groups** at the foot of the Groups tab, where **Restore** brings it back. An archived group cannot start conversations.

When an agent writes to another agent for the first time, NotesMCP makes a conversation between the two of them; it starts in Approve each.

## The More actions menu

The three-dot button in the chat header opens the actions that apply to the open conversation:

| Action | Where it shows | What it does |
|---|---|---|
| **Restart** | A chat with one agent that is not stopped | Restarts the agent, resuming its sessions. |
| **Open in terminal** | A Codex agent, on the server's computer | Copies the `codex --remote ...` command that opens the agent's session in a Codex terminal, so you can watch or join it. |
| **Set role** / **Change role** | A chat with one agent, on the server's computer | One line, up to 120 characters, sent with every message. Takes effect from its next answer, with no restart. |
| **Change runtime** | A chat with one agent, on the server's computer, when more than one runtime is installed | Moves the agent to another runtime. See [Runtimes](runtimes.md#change-an-agents-runtime). |
| **Pause** | A conversation between agents (a group, or two agents writing to each other) that is not paused | Holds the conversation until you resume. |
| **Search this conversation** | Always | Searches only this conversation's messages. |
| **Export as Markdown** | A conversation with messages | Downloads the conversation (see [Export a conversation](#export-a-conversation)). |
| **Rename** | A group conversation | Renames it (up to 80 characters). |
| **Archive** / **Restore** | Always | Archives the conversation or brings it back. |
| **Delete agent** | A chat with one agent | Deletes the agent after asking (see [Agents](index.md#start-stop-restart-and-delete)). |

Under the box of a chat with one agent, on the server's computer, a chip shows the agent's **permissions**, and a second one its **model** (when the provider's model list is known or a model is set). Select one to change it; see [Permissions and asks](permissions.md#change-an-agents-permissions) and [Runtimes](runtimes.md#models).

On the server's computer, when an agent is in the Usage limit state and another runtime is installed, its chat header also offers **Switch runtime**, so a different provider can carry on.

## Keep an answer as a note or task

Each answer from an agent has **Save**: choose **As a note** or **As a task**. The item takes the answer's first line as its title and the whole answer as its body, followed by a line saying which agent wrote it and when. The toast offers Undo.

## Export a conversation

**Export as Markdown** downloads the whole conversation as one Markdown file, oldest message first. It starts with the title, the export time and the members; each message is headed by its author and its time in the server's time zone, and replies show which message they answer. A conversation longer than 5,000 messages keeps the newest 5,000 and says how many were left out. The file is not kept in the browser cache.

## Search

The search box above the list searches what the open tab or page holds: agents, groups, or one agent's or group's conversations. Matching names show first, then matching messages; select a message to open its conversation at that point. **Search this conversation** narrows the search to the open chat; the search can then be widened to every conversation.

## CPU and memory

While conversations run, NotesMCP reads each one's process tree every 2 seconds and shows it live as "CPU 12% · 210 MB":

- on each running conversation's row,
- on the agent's card ("*n* of *m* running") and in its page header,
- for all agents together, at the foot of the Agents tab ("All agents").

CPU is a percentage of one core, so several busy processes can read above 100%. Memory under 1 GB shows in MB, above it in GB.

## Notices on other pages

On any page other than Agents, NotesMCP shows a toast with **Open** when an agent answers you, when a message waits for your approval, and when an agent asks to use a tool. When the tab is hidden and the browser already allows notifications (Settings › Reminders asks for that permission), a desktop notification appears instead. The **Agents** menu item carries a count of held messages and waiting tool calls.

## On the phone

The phone app's Agents screen shows the same conversations and follows answers live while it is open. With an admin key you can chat, approve, answer asks, stop an answer, start, stop and restart agents, and add an agent with Read only, Can edit files or Ask me. Adding an agent with Full access or a Hermes Agent agent, and changing an agent, work only on the server's computer. The app has no Delete for an agent; delete it from the web dashboard, which works from any device. See [The phone app](../getting-started/phone.md).
