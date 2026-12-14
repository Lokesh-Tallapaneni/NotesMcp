package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.MessageStatus
import java.time.Duration
import java.time.Instant

/** After this long a message nobody has taken says so, beside the reason its status gives, as on the web. */
val NO_ANSWER_AFTER: Duration = Duration.ofMinutes(5)

private val UNTAKEN = setOf(MessageStatus.SENT, MessageStatus.QUEUED, MessageStatus.WAITING)

/** Whether some recipient has not taken [post] yet, so how long it waits is worth counting. */
fun awaitsAnswer(post: ChatPost): Boolean = post.queuedOnPhone == null && post.recipients.any { it.status in UNTAKEN }

/** How long [post] has gone untaken, once that is [NO_ANSWER_AFTER] or more; null otherwise. */
fun noAnswerFor(post: ChatPost, now: Instant): Duration? {
    if (!awaitsAnswer(post)) return null
    val waited = Duration.between(post.createdAt, now)
    return waited.takeIf { it >= NO_ANSWER_AFTER }
}
