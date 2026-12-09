package app.notesmcp.android.domain.edit

import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PickDateTest {
    // A Wednesday.
    private val today = LocalDate.of(2026, 11, 25)

    @Test
    fun `quick add date words give a day`() {
        assertEquals(LocalDate.of(2026, 11, 27), PickDate.dayOf("fri", today))
        assertEquals(LocalDate.of(2026, 11, 26), PickDate.dayOf("Tomorrow", today))
        assertEquals(LocalDate.of(2026, 11, 30), PickDate.dayOf("next week", today))
        assertEquals(LocalDate.of(2026, 12, 4), PickDate.dayOf(" 2026-12-04 ", today))
    }

    @Test
    fun `anything that is not only a date gives nothing`() {
        assertNull(PickDate.dayOf("soon", today))
        assertNull(PickDate.dayOf("fri lunch", today))
        assertNull(PickDate.dayOf("fri #ops", today))
        assertNull(PickDate.dayOf("", today))
    }

    @Test
    fun `a day without a time is due at its local midnight, as on the web`() {
        assertEquals(
            "2026-11-27T00:00:00+05:30",
            PickDate.dueAt(LocalDate.of(2026, 11, 27), ZoneId.of("Asia/Kolkata"))
        )
    }
}
