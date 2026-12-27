package app.notesmcp.android.domain.model

/** What the server pushes that this app acts on. */
sealed interface LiveEvent {
    /** Something changed in a chat: a post, a status, its members or mode. */
    data class AgentChat(val chatId: String, val change: String) : LiveEvent

    /**
     * More of the answer an agent is writing; [text] and [thinking] add to what came before, [steps] replace by id.
     * [part] numbers the events of one turn from 1, so a repeated or missed one can be told.
     */
    data class AgentProgress(
        val agentId: String,
        val turnId: String,
        val chatId: String,
        val text: String,
        val thinking: String,
        val steps: List<TurnStep>,
        val moreSteps: Int,
        val part: Int,
        val done: Boolean,
        /** How many lines of the answer so far are finished blocks, drawn as markdown; the rest is still open. */
        val stableLines: Int = 0,
        /** The tool call waiting for you; every event carries it, null once it is answered. */
        val asking: ToolAsk? = null
    ) : LiveEvent

    /** A run of an automation began to wait, started, ended or was skipped; [runId] is null for several at once. */
    data class AgentRunChanged(val runId: String?, val status: String) : LiveEvent

    data class AgentSession(val id: String, val state: String) : LiveEvent

    /** What each running conversation uses now, every two seconds while one runs, once more when none does. */
    data class AgentUsage(val readings: UsageReadings) : LiveEvent

    /** Events were missed and cannot be replayed: what the screens show should be read again. */
    data object Gap : LiveEvent

    /** Items were written on the server (here or on another device): the visible lists should be read again. */
    data object ItemsChanged : LiveEvent
}
