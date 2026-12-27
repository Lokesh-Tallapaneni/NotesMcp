package app.notesmcp.android.domain.model

import java.time.Instant

/** What a managed agent is doing; [UNKNOWN] is a state this app does not know yet (the row still shows its words). */
/** [REMOVED]: the agent was deleted or its key revoked; its chats stay readable but it gets no messages. */
enum class AgentState { STARTING, IDLE, WORKING, LIMITED, STOPPED, FAILED, REMOVED, UNKNOWN }

/** The one button an agent offers, chosen by its state as on the web. */
/** What the person can do to a running agent; [STOP_ANSWER] ends the answer it is writing without trying it again. */
enum class AgentMainAction { START, STOP, RESTART, STOP_ANSWER }

/** Who a chat is with: one agent, two agents with each other, or a named group. */
enum class ChatKind { DIRECT, PAIR, GROUP, UNKNOWN }

/** Whether agents' messages to each other wait for you ([APPROVE]) or go at once ([AUTO]). */
enum class ChatMode { APPROVE, AUTO }

/**
 * Where a message is for one recipient. Declared from the one that most needs you to the most settled, so the worst
 * of several recipients is the first; [SENDING] is a message still in this phone's queue.
 */
enum class MessageStatus {
    SENDING,
    FAILED,

    /** You stopped the agent's answer before it wrote anything; your choice, not a failure. */
    STOPPED,

    WAITING_FOR_APPROVAL,
    NOT_SENT,
    WAITING,
    QUEUED,
    SENT,
    READ,
    ANSWERED,
    UNKNOWN
}

/** Why an agent's message has not gone out: it waits for you, or you chose not to send it. */
enum class HeldReason { APPROVAL, DECLINED }

/** One step an agent took while answering. */
/** STOPPED: still running when its turn ended (you stopped it, or a time limit did). */
enum class StepOutcome { RUNNING, DONE, FAILED, STOPPED, UNKNOWN }

data class ChatMember(
    val prefix: String,
    val name: String,
    /** Null for an agent you run yourself rather than one NotesMCP runs. */
    val agentId: String?,
    val state: AgentState?,
    val stateText: String?,
    /** The folder a managed agent works in; null for one run elsewhere. */
    val workdir: String? = null,
    /** What an idle managed agent waits for ("Waiting for Coder"); null when it waits for nothing. */
    val waitingFor: String? = null,
    /** When it entered [state]: a slow start counts from here. */
    val stateSince: Instant? = null,
    /** When a usage limit lets it answer again; null unless [AgentState.LIMITED] with a known reset. */
    val resumeAt: Instant? = null,
    /** What the person said it does ("Writes and runs tests"); set on the server's computer. */
    val role: String? = null,
    /** What the agent says it does, in its own words, when it registered. */
    val about: String? = null
) {
    /** The line shown beside its name: the person's [role], else the agent's own [about]. */
    val job: String? get() = role ?: about
}

/** The newest message for you that you have not opened: what an alert about the chat names. */
data class UnreadAnswer(val id: String, val at: Instant, val author: String, val preview: String)

/** An agent in the chat waiting since [at] for your Allow or Deny on a tool call ("Run npm test"); [id] answers it. */
data class ChatAsking(val id: String, val author: String, val label: String, val at: Instant)

/** The automation whose runs a conversation holds. */
data class ChatAutomation(val id: String, val name: String)

data class Chat(
    val id: String,
    val kind: ChatKind,
    val title: String,
    val mode: ChatMode,
    val paused: Boolean,
    val archived: Boolean,
    val members: List<ChatMember>,
    val lastActivityAt: Instant?,
    val preview: String?,
    val previewAuthor: String?,
    /** Agents' messages waiting for your approval. */
    val waiting: Int,
    /** A message for you that you have not opened yet: a bold row with a dot, never a count. */
    val unread: Boolean = false,
    /** That message; the preview is the chat's latest post, which may be your own. */
    val unreadAnswer: UnreadAnswer? = null,
    /** You paused it (Pause in the chat's menu), rather than the reply limit. */
    val pausedByYou: Boolean = false,
    /** A tool call waiting for your answer: it needs you like a message to approve. */
    val asking: ChatAsking? = null,
    /** Set when this is the conversation of a run: it is listed under its automation, in Runs. */
    val automation: ChatAutomation? = null
) {
    /** The first member waiting on another agent or on your approval, shown in place of the preview. */
    val waitingMember: ChatMember? get() = members.firstOrNull { it.waitingFor != null }
}

/** The chat list: chats with recent activity, and those whose agents have been gone a week. */
/** The chats, newest first; [allowed] is false for a key that may not read them (the section is not shown). */
/** A post that contains the searched text: where it is, who wrote it, and the post cut around the match. */
data class ChatSearchHit(
    val chatId: String,
    val chatTitle: String,
    val archived: Boolean,
    val postId: String,
    val author: String,
    val createdAt: Instant,
    val snippet: String
)

data class ChatList(
    val recent: List<Chat>,
    val older: List<Chat>,
    val allowed: Boolean = true,
    /** Archived chats, newest first: shown folded under the others, each with Restore. */
    val archived: List<Chat> = emptyList(),
    /** Agents' messages waiting for you, oldest first, across chats: the Waiting for you queue. */
    val held: List<HeldMessage> = emptyList()
)

/** One agent's message to another, held until you send it or not; [to] is the agent it is for. */
data class HeldMessage(
    val messageId: String,
    val chatId: String,
    val chatTitle: String,
    val author: String,
    val to: String,
    val body: String,
    /** Held because the agents kept answering each other, not because the chat asks first. */
    val hopLimit: Boolean = false
)

data class Recipient(
    val messageId: String,
    val prefix: String,
    val name: String,
    val status: MessageStatus,
    val reason: String?
)

data class ChatPost(
    val id: String,
    val chatId: String,
    val author: String,
    val authorPrefix: String,
    val mine: Boolean,
    val body: String,
    val createdAt: Instant,
    val replyTo: String?,
    val mentions: List<String>,
    val mentionsAll: Boolean,
    val held: HeldReason?,
    val editedBy: String?,
    /** A one-line notice from NotesMCP, such as a pair that paused. */
    val notice: Boolean,
    val recipients: List<Recipient>,
    /** Steps the turn behind an agent's answer took; 0 for anything else. */
    val steps: Int,
    /** The agent wrote this answer on its second try, after its session was restarted. */
    val afterRestart: Boolean = false,
    /** You stopped this answer part way; the body is what the agent wrote by then. */
    val stopped: Boolean = false,
    /** The queue row of a message this phone has not sent yet; null once the server has it. */
    val queuedOnPhone: Long? = null,
    /** The server refused it, so it waits in the queue for you to retry or discard it. */
    val stuckOnPhone: Boolean = false,
    /** Whole seconds the turn behind an agent's answer took; null for anything else. */
    val tookS: Long? = null,
    /** Held because the agents kept answering each other, not because the chat asks first. */
    val hopLimit: Boolean = false,
    /** This post is what a run told its agent, which nobody typed. */
    val run: RunPage? = null
) {
    /** An agent's answer to you: not yours, not a notice, not a message between agents, and on the server. */
    val isAnswer: Boolean get() = !mine && !notice && recipients.isEmpty() && queuedOnPhone == null

    /** The status that most needs you across recipients; Sending while on this phone, Failed if stuck there. */
    val status: MessageStatus?
        get() = when {
            stuckOnPhone -> MessageStatus.FAILED
            queuedOnPhone != null -> MessageStatus.SENDING
            else -> recipients.minOfOrNull { it.status }
        }
}

/**
 * One step of an answer: a tool call, or a helper agent the agent started ([helper]). A helper's own tool calls name
 * it as their [parent].
 */
data class TurnStep(
    val id: String,
    val label: String,
    val outcome: StepOutcome,
    val helper: Boolean = false,
    val parent: String = ""
)

/** A tool call waiting for your Allow or Deny (permissions "Ask me"): "Run npm test" and the exact command or paths. */
data class ToolAsk(val id: String, val label: String, val detail: String)

/** What an agent has written and done so far in the turn it is answering. */
data class TurnProgress(
    val agentId: String,
    val turnId: String,
    val chatId: String,
    val text: String,
    val thinking: String,
    val steps: List<TurnStep>,
    /** Steps left out of [steps] to keep it short. */
    val moreSteps: Int,
    /** How many live events this holds: the next one to apply is [part] + 1. */
    val part: Int,
    /** How many lines of [text] are finished blocks, drawn as markdown. */
    val stableLines: Int = 0,
    val asking: ToolAsk? = null
)

/** One open chat: its posts oldest first, your queued messages, approvals and answers in progress. */
data class ChatView(
    val chat: Chat,
    val posts: List<ChatPost>,
    val queued: List<ChatPost>,
    val held: List<String>,
    val progress: List<TurnProgress>,
    val nextCursor: String?
)
