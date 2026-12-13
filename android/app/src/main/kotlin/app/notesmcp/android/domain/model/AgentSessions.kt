package app.notesmcp.android.domain.model

import java.time.Instant

/** What a managed agent is doing; [UNKNOWN] is a state this app does not know yet (the row still shows its words). */
enum class AgentState { STARTING, IDLE, WORKING, STOPPED, FAILED, UNKNOWN }

/** What a managed agent may do in its working folder. */
enum class AgentPermission { READ_ONLY, EDIT, FULL, UNKNOWN }

/** The one button a row offers, chosen by its state as on the web. */
enum class AgentMainAction { START, STOP, RESTART }

/** A thread between [agentName] and [peerName] that waits after too many replies. */
data class PausedPair(val pair: String, val agentName: String, val peerName: String)

data class RunningAgent(
    val id: String,
    val name: String,
    val runtimeLabel: String,
    val state: AgentState,
    val stateText: String,
    val lastError: String?,
    val permission: AgentPermission,
    /** When the turn it is answering began; set only while [state] is [AgentState.WORKING]. */
    val workingSince: Instant?,
    val paused: List<PausedPair>
) {
    val mainAction: AgentMainAction
        get() = when (state) {
            AgentState.STOPPED -> AgentMainAction.START
            AgentState.FAILED -> AgentMainAction.RESTART
            else -> AgentMainAction.STOP
        }
}

/** The agents NotesMCP runs, whether this device may create them, and after how many replies a pair pauses. */
data class RunningAgents(val agents: List<RunningAgent>, val canManage: Boolean, val pairLimit: Int) {
    /** Each paused pair once, though both of its agents list it. */
    val pausedPairs: List<PausedPair>
        get() = agents.flatMap { it.paused }.distinctBy { it.pair }
}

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
enum class StepOutcome { RUNNING, DONE, FAILED, UNKNOWN }

data class ChatMember(
    val prefix: String,
    val name: String,
    /** Null for an agent you run yourself rather than one NotesMCP runs. */
    val agentId: String?,
    val state: AgentState?,
    val stateText: String?
)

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
    val waiting: Int
)

/** The chat list: chats with recent activity, and those whose agents have been gone a week. */
data class ChatList(val recent: List<Chat>, val older: List<Chat>)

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
    /** The queue row of a message this phone has not sent yet; null once the server has it. */
    val queuedOnPhone: Long? = null,
    /** The server refused it, so it waits in the queue for you to retry or discard it. */
    val stuckOnPhone: Boolean = false
) {
    /** The status that most needs you across recipients; Sending while on this phone, Failed if stuck there. */
    val status: MessageStatus?
        get() = when {
            stuckOnPhone -> MessageStatus.FAILED
            queuedOnPhone != null -> MessageStatus.SENDING
            else -> recipients.minOfOrNull { it.status }
        }
}

data class TurnStep(val id: String, val label: String, val outcome: StepOutcome)

/** What an agent has written and done so far in the turn it is answering. */
data class TurnProgress(
    val agentId: String,
    val turnId: String,
    val chatId: String,
    val text: String,
    val thinking: String,
    val steps: List<TurnStep>,
    /** Steps left out of [steps] to keep it short. */
    val moreSteps: Int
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
