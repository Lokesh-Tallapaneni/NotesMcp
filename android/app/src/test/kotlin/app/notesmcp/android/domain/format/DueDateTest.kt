package app.notesmcp.android.domain.format

import java.time.LocalDate
import java.time.LocalTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class DueDateTest {
    @Test
    fun `uses the day in the offset the server wrote`() {
        assertEquals(LocalDate.of(2026, 11, 8), dueDay("2026-11-08T17:00:00+05:30"))
        assertEquals(LocalDate.of(2026, 11, 13), dueDay("2026-11-13T23:30:00+00:00"))
    }

    @Test
    fun `a due date without a time has no clock, a timed one keeps its time where the server reads it`() {
        val india = java.time.ZoneId.of("Asia/Kolkata")
        assertNull(dueClock("2026-12-20T00:00:00+05:30", india))
        assertEquals(LocalTime.of(16, 0), dueClock("2026-12-20T16:00:00+05:30", india))
        // Midnight in New York is 10:30 in India: a time there, not a date-only due.
        assertEquals(LocalTime.of(10, 30), dueClock("2026-12-20T00:00:00-05:00", india))
        assertNull(dueClock(null))
        assertNull(dueClock("next friday"))
    }

    @Test
    fun `missing or blank is null`() {
        assertNull(dueDay(null))
        assertNull(dueDay(""))
        assertNull(dueDay("   "))
    }

    @Test
    fun `unreadable text is null instead of a crash`() {
        assertNull(dueDay("next friday"))
        assertNull(dueDay("2026-11-08"))
    }

    @Test
    fun `with the servers zone the day is the one the instant falls on there`() {
        val india = java.time.ZoneId.of("Asia/Kolkata")
        // 20:00 on the 20th in New York is 06:30 on the 21st in India.
        assertEquals(LocalDate.of(2026, 11, 20), dueDay("2026-11-20T20:00:00-05:00"))
        assertEquals(LocalDate.of(2026, 11, 21), dueDay("2026-11-20T20:00:00-05:00", india))
    }

    @Test
    fun `a due time already in the servers zone keeps its day`() {
        val india = java.time.ZoneId.of("Asia/Kolkata")
        assertEquals(LocalDate.of(2026, 11, 8), dueDay("2026-11-08T17:00:00+05:30", india))
        assertNull(dueDay("not a date", india))
    }
}
