package app.notesmcp.android.ui.common

import java.time.ZoneId
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test

class RowDatesTest {
    private val kolkata = ZoneId.of("Asia/Kolkata")

    @Test
    fun `a row date is the server's day, not the day of the offset the server wrote`() {
        // 01:45 on Dec 8 in Kolkata is still Dec 7 in UTC.
        assertEquals("Dec 8", shortDay("2026-12-07T20:15:00+00:00", kolkata, Locale.US))
    }

    @Test
    fun `the same moment west of UTC is the earlier day`() {
        assertEquals("Dec 7", shortDay("2026-12-08T02:00:00+00:00", ZoneId.of("America/New_York"), Locale.US))
    }

    @Test
    fun `unreadable text is shown as it came`() {
        assertEquals("yesterday", shortDay("yesterday", kolkata, Locale.US))
        assertEquals("", shortDay(null, kolkata, Locale.US))
    }
}
