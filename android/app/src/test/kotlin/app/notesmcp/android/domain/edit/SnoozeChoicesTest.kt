package app.notesmcp.android.domain.edit

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Test

/** The same choices and times as the web's NM.snoozeChoices. */
class SnoozeChoicesTest {
    private val kolkata = ZoneId.of("Asia/Kolkata")

    // Saturday 14 November 2026, 10:00 in Kolkata.
    private val morning = Instant.parse("2026-11-14T04:30:00Z")

    // The same day, 16:45: 17:00 is only a quarter of an hour away.
    private val lateAfternoon = Instant.parse("2026-11-14T11:15:00Z")

    private fun until(choice: SnoozeChoice, now: Instant = morning, zone: ZoneId = kolkata) =
        SnoozeChoices.until(choice, now, zone)

    @Test
    fun `later today is 17 00`() {
        assertEquals("2026-11-14T17:00+05:30", until(SnoozeChoice.LATER_TODAY))
    }

    @Test
    fun `tomorrow and next week are half past eight in the morning`() {
        assertEquals("2026-11-15T08:30+05:30", until(SnoozeChoice.TOMORROW))
        assertEquals("2026-11-16T08:30+05:30", until(SnoozeChoice.NEXT_WEEK))
    }

    @Test
    fun `later today is offered only while 17 00 is more than half an hour away`() {
        assertEquals(SnoozeChoice.entries, SnoozeChoices.offered(morning, kolkata))
        assertEquals(
            listOf(SnoozeChoice.TOMORROW, SnoozeChoice.NEXT_WEEK),
            SnoozeChoices.offered(lateAfternoon, kolkata)
        )
    }

    @Test
    fun `next week on a monday is the monday after`() {
        val monday = Instant.parse("2026-11-16T04:30:00Z")
        assertEquals(LocalDate.of(2026, 11, 23), SnoozeChoices.day(SnoozeChoice.NEXT_WEEK, monday, kolkata))
    }

    @Test
    fun `the server's zone decides the day not the phone's`() {
        assertEquals("2026-11-15T08:30Z", until(SnoozeChoice.TOMORROW, zone = ZoneId.of("UTC")))
    }
}
