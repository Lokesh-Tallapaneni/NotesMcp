package app.notesmcp.android.domain.edit

import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SnoozeChoicesTest {
    private val kolkata = ZoneId.of("Asia/Kolkata")

    // Saturday 14 November 2026, 20:30 in Kolkata.
    private val now = Instant.parse("2026-11-14T15:00:00Z")

    private fun until(choice: SnoozeChoice, zone: ZoneId = kolkata) = SnoozeChoices.until(choice, now, zone)

    @Test
    fun `tomorrow is 9 in the morning on the server's day`() {
        assertEquals("2026-11-15T09:00+05:30", until(SnoozeChoice.TOMORROW))
    }

    @Test
    fun `weekend on a saturday means the next saturday`() {
        assertEquals("2026-11-21T09:00+05:30", until(SnoozeChoice.WEEKEND))
    }

    @Test
    fun `next week is the coming monday`() {
        assertEquals("2026-11-16T09:00+05:30", until(SnoozeChoice.NEXT_WEEK))
    }

    @Test
    fun `later today is three hours on from the current hour`() {
        assertEquals("2026-11-14T23:00+05:30", until(SnoozeChoice.LATER_TODAY))
    }

    @Test
    fun `the server's zone decides the day not the phone's`() {
        val utc = until(SnoozeChoice.TOMORROW, ZoneId.of("UTC"))
        assertEquals("2026-11-15T09:00Z", utc)
    }

    @Test
    fun `every choice is in the future`() {
        SnoozeChoice.entries.forEach { choice ->
            assertTrue(OffsetDateTime.parse(until(choice)).toInstant().isAfter(now))
        }
    }
}
