package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.model.RunStatus
import app.notesmcp.android.domain.model.RunsView

/** The runs waiting for the person, in one notice: [runId], the one waiting longest, is what a tap opens. */
data class RunNotice(
    val runId: String,
    val automation: String,
    val title: String,
    val waiting: Int,
    /** The runs this notice tells of, so each is announced once. */
    val keys: List<String>
)

/** Whether to say that runs wait. Pure: no storage. */
object AgentRunNotices {
    /** Null unless a run waits that was not announced yet; the notice then names every waiting one. */
    fun plan(view: RunsView, alreadyShown: Set<String>): RunNotice? {
        val waiting = view.groups.flatMap { group ->
            group.runs.filter { it.status == RunStatus.WAITING }.map { group.name to it }
        }
        val keys = waiting.map { (_, run) -> "run:${run.id}" }
        if (keys.all { it in alreadyShown }) return null
        val (automation, first) = waiting.minBy { (_, run) -> run.at }
        return RunNotice(first.id, automation, first.title, view.waiting, keys)
    }
}
