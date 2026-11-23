package app.notesmcp.android.data.repository

import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Test

class ListsDayTest {
    private val today = LocalDate.of(2026, 11, 24)

    @Test
    fun `lists saved yesterday keep yesterday's date and are marked earlier`() {
        assertEquals(ListsDay(LocalDate.of(2026, 11, 23), earlier = true), listsDay("2026-11-23", today))
    }

    @Test
    fun `lists for today are not marked`() {
        assertEquals(ListsDay(today, earlier = false), listsDay("2026-11-24", today))
    }

    @Test
    fun `no saved date or an unreadable one counts as today's`() {
        assertEquals(ListsDay(today, earlier = false), listsDay(null, today))
        assertEquals(ListsDay(today, earlier = false), listsDay("24/11/2026", today))
    }
}
