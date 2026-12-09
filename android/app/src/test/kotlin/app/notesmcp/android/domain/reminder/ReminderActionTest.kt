package app.notesmcp.android.domain.reminder

import app.notesmcp.android.domain.edit.ItemAction
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ReminderActionTest {
    private val now = Instant.parse("2026-11-25T10:20:00Z")
    private val zone = ZoneId.of("Asia/Kolkata")

    @Test
    fun `complete finishes the task`() {
        assertEquals(ItemAction.Complete(), ReminderAction.COMPLETE.toItemAction(now, zone))
    }

    @Test
    fun `snooze hides it until later today, after now`() {
        val snooze = ReminderAction.SNOOZE.toItemAction(now, zone) as ItemAction.Snooze
        val until = OffsetDateTime.parse(snooze.until).toInstant()
        assertTrue(until.isAfter(now))
    }

    @Test
    fun `in the evening snooze waits until tomorrow morning, never a time already past`() {
        val evening = Instant.parse("2026-11-25T15:30:00Z") // 21:00 in Kolkata
        val snooze = ReminderAction.SNOOZE.toItemAction(evening, zone) as ItemAction.Snooze
        assertEquals("2026-11-26T08:30+05:30", snooze.until)
    }

    @Test
    fun `only the two known actions are read from an intent`() {
        assertEquals(ReminderAction.COMPLETE, ReminderAction.parse("complete"))
        assertEquals(ReminderAction.SNOOZE, ReminderAction.parse("snooze"))
        assertNull(ReminderAction.parse("archive"))
        assertNull(ReminderAction.parse(null))
        assertNull(ReminderAction.parse(""))
    }
}
