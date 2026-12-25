package app.notesmcp.android.domain.model

import java.time.Instant

/** CPU as a percent of one core (above 100 when several cores work) and memory in bytes. */
data class Usage(val cpuPercent: Double, val memoryBytes: Long)

/** One conversation on an agent's or a group's page. */
data class ConversationRow(
    val chat: Chat,
    /** Its name in its agent's or group's list: its own, "First conversation" or "New conversation". */
    val title: String,
    val running: Boolean,
    /** The agent already runs as many conversations as it may; this one waits for one to finish. */
    val waitingForRoom: Boolean,
    val usage: Usage?
)

/**
 * Whether it runs now. A live reading lists every running conversation, so once one came it decides: one it leaves
 * out has stopped (an idle conversation closed) although the page read before still says it runs.
 */
fun ConversationRow.isRunning(readings: UsageReadings?): Boolean = readings?.byChat?.containsKey(chat.id) ?: running

/** Its CPU and memory while it runs: from the live [readings] once one came, else the page's own. */
fun ConversationRow.usageNow(readings: UsageReadings?): Usage? =
    (readings?.byChat?.get(chat.id) ?: usage.takeIf { readings == null })?.takeIf { isRunning(readings) }

/** An agent's card: its state, how many conversations it has and runs, and the latest one. */
data class AgentCard(
    val agent: ChatMember,
    val runtimeLabel: String,
    val conversations: Int,
    val running: Int,
    val waiting: Int,
    val unread: Boolean,
    val lastActivityAt: Instant?,
    val preview: String?,
    /** Its runtime can start a conversation that remembers the latest one. */
    val canRemember: Boolean,
    val usage: Usage?
)

data class ConversationLimits(val idleMinutes: Int, val atOnce: Int)

data class AgentsView(
    val agents: List<AgentCard>,
    val held: List<HeldMessage>,
    val limits: ConversationLimits,
    val usage: Usage?,
    /** Chats under no agent this server runs and in no group: a removed agent's, a session run elsewhere. */
    val others: List<Chat>
)

data class AgentPage(
    val card: AgentCard,
    val conversations: List<ConversationRow>,
    val archived: List<Chat>,
    /** The conversation a remembering start copies, by its name (it may be archived); null when there is none. */
    val rememberFrom: String?
) {
    /** What a remembering start copies, named in the New conversation dialog: the server's [rememberFrom]. */
    val rememberSource: String? get() = rememberFrom

    /** Remembering can be chosen: the runtime can copy a session and there is a saved one to copy. */
    val canStartRemembering: Boolean get() = card.canRemember && rememberFrom != null
}

data class GroupCard(
    val id: String,
    val name: String,
    val mode: ChatMode,
    val archived: Boolean,
    val members: List<ChatMember>,
    val conversations: Int,
    val running: Int,
    val waiting: Int,
    val unread: Boolean,
    val lastActivityAt: Instant?,
    val preview: String?,
    val previewAuthor: String?,
    /** Members whose runtime can carry the latest conversation into a new one. */
    val remembers: List<String>
)

data class GroupsView(val groups: List<GroupCard>, val archived: List<GroupCard>)

data class GroupPage(val card: GroupCard, val conversations: List<ConversationRow>, val archived: List<Chat>)

/** How a new conversation starts: with no memory, or with a copy of the latest one. */
enum class ConversationStart { FRESH, REMEMBER }

/** A conversation just started; [fresh] names members that start fresh although remembering was asked. */
data class NewConversation(val chat: Chat, val fresh: List<String>)

/** The live readings of one moment, by agent id and by chat id (a group's chat sums its members). */
data class UsageReadings(val byAgent: Map<String, Usage>, val byChat: Map<String, Usage>, val total: Usage?)
