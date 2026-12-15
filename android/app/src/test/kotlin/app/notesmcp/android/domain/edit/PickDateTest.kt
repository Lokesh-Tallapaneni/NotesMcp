package app.notesmcp.android.domain.edit

import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PickDateTest {
    // A Wednesday.
    private val today = LocalDate.of(2026, 11, 25)
    private val morning = LocalTime.of(9, 0)

    @Test
    fun `quick add date words give a day`() {
        assertEquals(LocalDate.of(2026, 11, 27), PickDate.dayOf(now = morning, text = "fri", today = today))
        assertEquals(LocalDate.of(2026, 11, 26), PickDate.dayOf(now = morning, text = "Tomorrow", today = today))
        assertEquals(LocalDate.of(2026, 11, 30), PickDate.dayOf(now = morning, text = "next week", today = today))
        assertEquals(LocalDate.of(2026, 12, 4), PickDate.dayOf(now = morning, text = " 2026-12-04 ", today = today))
    }

    @Test
    fun `anything that is not only a date gives nothing`() {
        assertNull(PickDate.dayOf(now = morning, text = "soon", today = today))
        assertNull(PickDate.dayOf(now = morning, text = "fri lunch", today = today))
        assertNull(PickDate.dayOf(now = morning, text = "fri #ops", today = today))
        assertNull(PickDate.dayOf(now = morning, text = "", today = today))
    }

    @Test
    fun `a day without a time is due at its local midnight, as on the web`() {
        assertEquals(
            "2026-11-27T00:00:00+05:30",
            PickDate.dueAt(LocalDate.of(2026, 11, 27), ZoneId.of("Asia/Kolkata"))
        )
    }

    @Test
    fun `a time alone that has passed today means tomorrow, as in quick add`() {
        val afternoon = LocalTime.of(16, 0)
        assertEquals(PickedDue(today.plusDays(1), LocalTime.of(15, 0)), PickDate.whenOf("3pm", today, afternoon))
        assertEquals(PickedDue(today, LocalTime.of(17, 0)), PickDate.whenOf("5pm", today, afternoon))
    }

    @Test
    fun `a marked time in two words is all time, with nothing left over`() {
        assertEquals(
            PickedDue(today.plusDays(1), LocalTime.of(21, 30)),
            PickDate.whenOf("tomorrow !9:30 pm", today, morning)
        )
        assertEquals(
            PickedDue(today.plusDays(1), LocalTime.of(21, 30)),
            PickDate.whenOf("tomorrow !9:30pm", today, morning)
        )
    }
}
