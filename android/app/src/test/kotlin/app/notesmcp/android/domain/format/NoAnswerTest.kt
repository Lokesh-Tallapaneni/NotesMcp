package app.notesmcp.android.domain.format

import app.notesmcp.android.domain.model.ChatPost
import app.notesmcp.android.domain.model.MessageStatus
import app.notesmcp.android.domain.model.Recipient
import java.time.Duration
import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NoAnswerTest {
    private val at = Instant.parse("2026-12-15T10:00:00Z")

    private fun post(vararg statuses: MessageStatus, onPhone: Long? = null) = ChatPost(
        id = "p",
        chatId = "c",
        author = "You",
        authorPrefix = "me",
        mine = true,
        body = "hi",
        createdAt = at,
        replyTo = null,
        mentions = emptyList(),
        mentionsAll = false,
        held = null,
        editedBy = null,
        notice = false,
        recipients = statuses.mapIndexed { i, s -> Recipient("m$i", "a$i", "A$i", s, null) },
        steps = 0,
        queuedOnPhone = onPhone
    )

    @Test
    fun aMessageNobodyTookCountsFromFiveMinutes() {
        val queued = post(MessageStatus.QUEUED)
        val half = post(MessageStatus.ANSWERED, MessageStatus.WAITING)
        assertNull(noAnswerFor(queued, at.plusSeconds(299)))
        assertEquals(Duration.ofMinutes(12), noAnswerFor(queued, at.plusSeconds(720)))
        assertEquals(Duration.ofMinutes(5), noAnswerFor(half, at.plusSeconds(300)))
    }

    @Test
    fun aTakenOrUnsentMessageIsNotCounted() {
        val later = at.plusSeconds(3600)
        assertNull(noAnswerFor(post(MessageStatus.READ), later))
        assertNull(noAnswerFor(post(MessageStatus.ANSWERED), later))
        assertNull(noAnswerFor(post(MessageStatus.FAILED), later))
        assertNull(noAnswerFor(post(MessageStatus.SENT, onPhone = 3L), later))
    }
}
