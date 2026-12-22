package app.notesmcp.android.domain.model

/** The state of a task as the server reports it. Notes have no status. */
enum class TaskStatus {
    OPEN,
    WAITING,
    OVERDUE,
    DONE,
    PLACEHOLDER;

    companion object {
        fun parse(value: String): TaskStatus? = entries.firstOrNull { it.name.equals(value, ignoreCase = true) }
    }
}

enum class Priority {
    URGENT,
    HIGH,
    MEDIUM,
    LOW;

    companion object {
        fun parse(value: String?): Priority? = entries.firstOrNull { it.name.equals(value, ignoreCase = true) }
    }
}

/** One row in a task list. [dueAt] is the server's ISO text; formatting happens in the UI layer. */
data class TaskSummary(
    val id: String,
    val title: String,
    val status: TaskStatus,
    val daysOverdue: Int,
    val dueAt: String?,
    val done: Boolean,
    val projectName: String?,
    val source: String,
    val tags: List<String>,
    val priority: Priority?,
    val waitingOn: Int,
    val holdsUp: Int,
    val pending: Boolean,
    val assignedToMe: Boolean = false,
    /** Who a local task is assigned to (free text); null when nobody or a synced task. */
    val assignee: String? = null,
    /** How people quote the task: "#123", or its source's own number ("repo#42"). */
    val ref: String? = null
) {
    /** Mine: what a source marks as mine, or a local task under [myName] (trimmed, any case), as on the web. */
    fun isMine(myName: String?): Boolean {
        val me = myName?.trim().orEmpty()
        return assignedToMe || (me.isNotEmpty() && assignee?.trim()?.equals(me, ignoreCase = true) == true)
    }
}

/** The groups of the Today screen, in server order. */
data class TodayContent(
    val date: java.time.LocalDate,
    val actNow: List<TaskSummary>,
    val holdingUp: List<TaskSummary>,
    val restOfWeek: List<TaskSummary>,
    val backFromSnooze: List<TaskSummary>,
    /** The workload, chart, week and recent edits from the same answer as the lists; null before the first one. */
    val extras: TodayExtras? = null,
    /** The lists were made for an earlier day than the server's today (the phone was offline past midnight). */
    val fromEarlierDay: Boolean = false,
    /** Overdue tasks the server left out of [actNow] (it sends the oldest 100); they are on the Tasks screen. */
    val actNowHidden: Int = 0
) {
    /** Everything that needs action now, the rows left out included. */
    val actNowCount: Int get() = actNow.size + actNowHidden

    val isEmpty: Boolean get() = actNow.isEmpty() &&
        holdingUp.isEmpty() &&
        restOfWeek.isEmpty() &&
        backFromSnooze.isEmpty()
}

/** Counts shown as badges on navigation entries. */
data class NavCounts(
    val inbox: Int,
    val tasks: Int,
    val notes: Int,
    val today: Int,
    val sourcesAttention: Int,
    /** Agent changes waiting for review, badged on the Menu entry. */
    val review: Int = 0,
    /** Agents' messages to each other waiting for your approval, badged on Agents. */
    val agents: Int = 0,
    /** Of review, agents and records, the screens with something in them; null until the server has said. */
    val pagesInUse: Set<String>? = null,
    /** The sidebar's projects, listed in the Menu under Projects. */
    val projects: List<NavProject> = emptyList()
)

/** A project the sidebar lists: [starred] by the person, or (none starred) one of the busiest. Named by path. */
data class NavProject(val id: String, val name: String, val starred: Boolean)
