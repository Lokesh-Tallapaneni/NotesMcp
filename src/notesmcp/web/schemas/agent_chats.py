"""Agent chats on the Agents page and the phone."""

from __future__ import annotations

from pydantic import Field

from notesmcp.web.schemas._base import WireModel
from notesmcp.web.schemas.common import PageFields


class AgentChatMemberResponse(WireModel):
    prefix: str
    name: str
    # Null for an agent run outside this server.
    agent_id: str | None
    state: str | None
    state_text: str | None
    workdir: str | None
    # What an idle managed agent waits for ("Waiting for Coder"), else null.
    waiting_for: str | None = None
    # When it entered its state; when a usage limit lets it answer again (state limited).
    state_since: str | None = None
    resume_at: str | None = None
    # What the person said a managed agent does ("Writes and runs tests"), else null.
    role: str | None = None
    about: str | None = None


class AgentChatRecipientResponse(WireModel):
    message_id: str
    prefix: str
    name: str
    # waiting_for_approval, not_sent, queued, waiting, sent, read, answered, stopped or failed.
    status: str
    reason: str | None


class AgentChatAskingResponse(WireModel):
    # The ask's id (answered at /agent-chats/{chat}/asks/{id}), the agent that asks, what it would
    # do, and since when.
    id: str
    author: str
    label: str
    at: str


class AutomationAgentRunResponse(WireModel):
    id: str
    automation_id: str
    # The item or record that started it.
    title: str
    event: str
    # waiting (for your Run or Skip), queued, working, done, skipped or failed.
    status: str
    # The same in words, with the reason: "Done, 3 changes", "Skipped by you".
    status_text: str
    agent_id: str
    agent_name: str
    item_id: str | None
    record_id: str | None
    # The conversation it runs in; null before it starts.
    chat_id: str | None
    changes: int
    # The step its agent waits for your Allow or Deny on; null when none.
    asking: AgentChatAskingResponse | None
    at: str


class AutomationAgentRunPageResponse(WireModel):
    run: AutomationAgentRunResponse
    automation_name: str
    # What the agent is told, and what it is given beside it as information only.
    prompt: str
    about: str
    queued_at: str
    # When a run that still waits for you is skipped; null otherwise.
    expires_at: str | None


class AgentChatAutomationResponse(WireModel):
    id: str
    name: str


class AgentChatPostResponse(WireModel):
    id: str
    chat_id: str
    author: str
    author_prefix: str
    mine: bool
    body: str
    # The body as safe HTML: markdown rendered, raw HTML escaped.
    rendered_body: str
    created_at: str
    reply_to: str | None
    mentions: list[str]
    mentions_all: bool
    # approval (waiting for you), declined, or null.
    held: str | None
    edited_by: str | None
    notice: bool
    recipients: list[AgentChatRecipientResponse]
    # Steps the turn behind an agent's answer took; 0 for anything else.
    steps: int
    # Written on the agent's second try, after its session was restarted.
    after_restart: bool = False
    # The person stopped this answer part way; the body is what was written by then.
    stopped: bool = False
    # Whole seconds the turn behind an agent's answer took; null for anything else.
    took_s: int | None = None
    # Held because agents kept answering each other, not by the chat's mode.
    hop_limit: bool = False
    # Set when this is the prompt of an automation's run.
    run: AutomationAgentRunPageResponse | None = None


class AgentUnreadAnswerResponse(WireModel):
    id: str
    at: str
    author: str
    preview: str


class AgentChatResponse(WireModel):
    id: str
    # direct, pair or group.
    kind: str
    title: str
    # approve or auto.
    mode: str
    paused: bool
    archived: bool
    members: list[AgentChatMemberResponse]
    # Null for an agent's chat where nothing was said yet.
    last_activity_at: str | None
    preview: str | None
    preview_author: str | None
    # Agents' messages waiting for your approval.
    waiting: int
    # A message for you that you have not opened yet.
    unread: bool = False
    # That message, which the latest post (the preview) may not be; null when nothing is unread.
    unread_answer: AgentUnreadAnswerResponse | None = None
    # Paused by you (Pause in the header), not by the reply limit.
    paused_by_you: bool = False
    # An agent here waits for your Allow or Deny on a tool call (permissions "Ask me").
    asking: AgentChatAskingResponse | None = None
    # The group this conversation belongs to; None for a chat with one agent or two agents.
    group_id: str | None = None
    # The automation whose runs this conversation holds; null for the others.
    automation: AgentChatAutomationResponse | None = None


class AgentChatsResponse(PageFields):
    items: list[AgentChatResponse]


class AgentHeldMessageResponse(WireModel):
    message_id: str
    chat_id: str
    chat_title: str
    author: str
    # The agent it is for.
    to: str
    body: str
    created_at: str
    # Held because agents kept answering each other, not by the chat's mode.
    hop_limit: bool = False


class AgentChatListResponse(WireModel):
    recent: list[AgentChatResponse]
    # Chats whose agents are neither running nor seen in the last 7 days.
    older: list[AgentChatResponse]
    # Archived chats, newest activity first: shown apart, restored by hand.
    archived: list[AgentChatResponse] = Field(default_factory=list)
    # Agents' messages waiting for the person, oldest first, across chats.
    held: list[AgentHeldMessageResponse] = Field(default_factory=list)


class AgentChatStepResponse(WireModel):
    id: str
    label: str
    # running, done, failed, or stopped (still running when its turn ended).
    outcome: str
    # "helper" for a helper agent the agent started, "tool" for a tool call.
    kind: str = "tool"
    # The helper step this tool call was made by; empty for the agent's own.
    parent: str = ""


class AgentChatStoppedResponse(WireModel):
    # The agents whose answers were stopped.
    stopped: list[str]


class AgentChatStepsResponse(WireModel):
    # In the order the agent took them.
    items: list[AgentChatStepResponse]


class AgentChatSearchHitResponse(WireModel):
    chat_id: str
    chat_title: str
    archived: bool
    post_id: str
    # "You", the agent's name, or NotesMCP.
    author: str
    created_at: str
    # The post on one line, cut around the first match with an ellipsis.
    snippet: str


class AgentChatSearchResponse(PageFields):
    # Newest first, at most ``limit``; ``total`` is how many were found.
    items: list[AgentChatSearchHitResponse]


class AgentChatAskResponse(WireModel):
    # Answer it with POST /agent-chats/{chat_id}/asks/{id}.
    id: str
    # The step it would be ("Run npm test") and what exactly: the command or the paths.
    label: str
    detail: str
    # When it started waiting; refused 30 minutes later.
    at: str


class AgentChatAskAnsweredResponse(WireModel):
    allow: bool


class AgentChatProgressResponse(WireModel):
    agent_id: str
    turn_id: str
    chat_id: str
    text: str
    thinking: str
    steps: list[AgentChatStepResponse]
    more_steps: int
    # The last live event this holds; a client applies only the events after it.
    part: int
    # The finished blocks of text as markdown; the lines after stable_lines are still open.
    html: str = ""
    stable_lines: int = 0
    # A tool call waiting for your Allow or Deny (permissions "Ask me"); null when none is.
    asking: AgentChatAskResponse | None = None


class AgentChatViewResponse(WireModel):
    chat: AgentChatResponse
    # Oldest first; next_cursor reads the page before.
    posts: list[AgentChatPostResponse]
    # Your messages the agent reads after its current answer, oldest first.
    queued: list[AgentChatPostResponse]
    # Message ids waiting for your approval.
    held: list[str]
    progress: list[AgentChatProgressResponse]
    next_cursor: str | None
