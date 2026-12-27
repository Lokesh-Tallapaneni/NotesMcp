package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.RunStatus

private const val MINUTE = 60L

/** How long a run took, in words as on the web: "41 s", "2 min 5 s", "1 h 3 min". */
fun tookText(seconds: Long): String {
    val minutes = seconds / MINUTE
    val rest = seconds % MINUTE
    return when {
        minutes == 0L -> "$seconds s"
        minutes >= MINUTE -> "${minutes / MINUTE} h ${minutes % MINUTE} min"
        rest == 0L -> "$minutes min"
        else -> "$minutes min $rest s"
    }
}

/**
 * How many changes to name under the answer at [index] of a run's conversation: those of the run told before it, on
 * its first answer only and once it ended. 0 when there is nothing to name.
 */
fun changesUnder(posts: List<ChatPost>, index: Int): Int {
    val post = posts[index]
    if (post.mine || post.notice || post.run != null) return 0
    val before = posts.subList(0, index).lastOrNull { it.run != null || (!it.mine && !it.notice) }
    val told = before?.run?.run ?: return 0
    return if (told.status == RunStatus.WORKING) 0 else told.changes
}
