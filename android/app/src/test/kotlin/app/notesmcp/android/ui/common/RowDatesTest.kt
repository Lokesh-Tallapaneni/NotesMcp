package app.notesmcp.android.ui.common

import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test

class RowDatesTest {
    private val kolkata = ZoneId.of("Asia/Kolkata")

    @Test
    fun `a row date is the server's day, not the day of the offset the server wrote`() {
        // 01:45 on Dec 8 in Kolkata is still Dec 7 in UTC.
        assertEquals("8 Dec", shortDay("2026-12-07T20:15:00+00:00", kolkata, Locale.US))
    }

    @Test
    fun `the same moment west of UTC is the earlier day`() {
        assertEquals("7 Dec", shortDay("2026-12-08T02:00:00+00:00", ZoneId.of("America/New_York"), Locale.US))
    }

    @Test
    fun `unreadable text is shown as it came`() {
        assertEquals("yesterday", shortDay("yesterday", kolkata, Locale.US))
        assertEquals("", shortDay(null, kolkata, Locale.US))
    }

    @Test
    fun `a full date and time puts the day first, as the due day above it does`() {
        val clock = DateTimeFormatter.ofPattern("h:mm a", Locale.US)
        // Was "Dec 22, 2026, 7:05 PM" under "Due Wed 2 Dec" on the same page.
        assertEquals("22 Dec 2026, 7:05 PM", dayAndTime("2026-12-22T13:35:00+00:00", kolkata, Locale.US, clock))
    }

    @Test
    fun `an unreadable stamp is shown as it came`() {
        assertEquals("soon", dayAndTime("soon", kolkata, Locale.US, DateTimeFormatter.ofPattern("HH:mm")))
    }
}
