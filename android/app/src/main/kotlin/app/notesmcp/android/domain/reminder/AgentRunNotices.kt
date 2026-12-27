package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.RunsView
import java.time.Instant

/** The runs waiting for the person, in one notice: [runId], the one waiting longest, is what a tap opens. */
data class RunNotice(
    val runId: String,
    val automation: String,
    val title: String,
    val waiting: Int,
    /** The runs this notice tells of, so each is announced once. */
    val keys: List<String>,
    /** One of them was not announced yet; otherwise the notice only keeps a shown one's number right. */
    val fresh: Boolean
)

/** What to say about runs: those that wait for you, and what their agents ask. Pure: no storage. */
object AgentRunNotices {
    /** Every waiting run in one notice; null when none waits. */
    fun plan(view: RunsView, alreadyShown: Set<String>): RunNotice? {
        val waiting = view.groups.flatMap { group ->
            group.runs.filter { it.status == RunStatus.WAITING }.map { group.name to it }
        }
        val keys = waiting.map { (_, run) -> "run:${run.id}" }
        val (automation, first) = waiting.minByOrNull { (_, run) -> run.at } ?: return null
        return RunNotice(first.id, automation, first.title, view.waiting, keys, keys.any { it !in alreadyShown })
    }

    /**
     * Tool calls the agents of runs wait to be allowed. A run's conversation is not in the chat list, so
     * [AgentChatNotices.plan] never sees these; one in both has the same key.
     */
    fun asks(view: RunsView, now: Instant, alreadyShown: Set<String>): List<ChatAlert> = view.groups
        .flatMap { group ->
            group.runs.mapNotNull { run -> run.chatId?.let { askAlert(it, run.title, run.asking) } } +
                listOfNotNull(group.ongoing?.let { askAlert(it.chatId, group.name, it.asking) })
        }
        .distinctBy { (alert, _) -> alert.key }
        .filter { (alert, at) -> at >= now.minus(AgentChatNotices.WINDOW) && alert.key !in alreadyShown }
        .map { it.first }

    /** An agent works on a run, so its ask may come within minutes; one that waits its turn can wait for days. */
    fun checkSoon(view: RunsView): Boolean = view.groups
        .flatMap { group -> group.runs.map { it.status } + listOfNotNull(group.ongoing?.status) }
        .any { it == RunStatus.WORKING }
}
