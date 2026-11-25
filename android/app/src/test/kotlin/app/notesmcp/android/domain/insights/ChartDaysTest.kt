package app.notesmcp.android.domain.insights

import app.notesmcp.android.domain.model.DayCount
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ChartDaysTest {
    @Test
    fun `quiet days are filled with zero and the run ends on the latest day`() {
        val days = ChartDays.fill(listOf(DayCount("2026-11-20", 2, 1), DayCount("2026-11-23", 3, 0)), span = 5)
        assertEquals(listOf("2026-11-19", "2026-11-20", "2026-11-21", "2026-11-22", "2026-11-23"), days.map { it.day })
        assertEquals(listOf(0, 2, 0, 0, 3), days.map { it.created })
        assertEquals(listOf(0, 1, 0, 0, 0), days.map { it.done })
    }

    @Test
    fun `the default span is two weeks`() {
        assertEquals(14, ChartDays.fill(listOf(DayCount("2026-11-23", 1, 1))).size)
    }

    @Test
    fun `days older than the span drop out`() {
        val days = ChartDays.fill(listOf(DayCount("2026-11-01", 9, 9), DayCount("2026-11-23", 1, 0)), span = 3)
        assertEquals(1, days.sumOf { it.created })
    }

    @Test
    fun `nothing readable gives no days`() {
        assertTrue(ChartDays.fill(listOf(DayCount("yesterday", 1, 1))).isEmpty())
        assertTrue(ChartDays.fill(emptyList()).isEmpty())
    }
}
