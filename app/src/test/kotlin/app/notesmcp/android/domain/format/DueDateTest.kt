package app.notesmcp.android.domain.format

import java.time.LocalDate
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
}
