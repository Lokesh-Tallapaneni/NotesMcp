package app.notesmcp.android.domain.time

import java.time.Instant
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Test

class ServerDayTest {
    private val lateUtc = Instant.parse("2026-11-13T22:00:00Z")

    @Test
    fun `no time zone means utc`() {
        assertEquals(LocalDate.of(2026, 11, 13), ServerDay.today(lateUtc, null))
        assertEquals(LocalDate.of(2026, 11, 13), ServerDay.today(lateUtc, ""))
    }

    @Test
    fun `a zone ahead of utc is already tomorrow`() {
        assertEquals(LocalDate.of(2026, 11, 14), ServerDay.today(lateUtc, "Asia/Kolkata"))
    }

    @Test
    fun `a zone behind utc is still today`() {
        assertEquals(LocalDate.of(2026, 11, 13), ServerDay.today(lateUtc, "America/Los_Angeles"))
    }

    @Test
    fun `an unknown zone name falls back to utc`() {
        assertEquals(LocalDate.of(2026, 11, 13), ServerDay.today(lateUtc, "Mars/Olympus"))
    }
}
