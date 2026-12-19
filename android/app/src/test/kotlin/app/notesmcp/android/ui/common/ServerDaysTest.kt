package app.notesmcp.android.ui.common

import app.notesmcp.android.core.time.AppClock
import java.time.Instant
import java.time.LocalDate
import kotlinx.coroutines.flow.take
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

class ServerDaysTest {
    @Test
    fun `the day moves on at the server's midnight and repeats nothing in between`() = runTest {
        var now = Instant.parse("2026-12-18T22:59:00Z")
        val clock = AppClock { now.also { now = now.plusSeconds(30) } }
        // Europe/Berlin is UTC+1 in December, so its midnight is 23:00 UTC.
        val days = serverDays(clock, "Europe/Berlin").take(2).toList()
        assertEquals(listOf(LocalDate.parse("2026-12-18"), LocalDate.parse("2026-12-19")), days)
    }
}
