package app.notesmcp.android.ui.feature

import androidx.test.platform.app.InstrumentationRegistry
import app.notesmcp.android.ui.common.RowWords
import app.notesmcp.android.ui.common.dueWords
import java.time.LocalDate
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test

/** A row says when a task is due in the web's words (NM.day): "Due Today", "Due Tomorrow", "Due Sun 20 Dec". */
class RowDueWordsTest {
    private val words = RowWords(
        InstrumentationRegistry.getInstrumentation().targetContext.resources,
        ZoneOffset.UTC,
        DateTimeFormatter.ofPattern("EEE d MMM", Locale.UK),
        today = LocalDate.of(2026, 12, 16)
    )

    @Test
    fun aTaskDueTodaySaysToday() {
        assertEquals("Due Today", dueWords(0, "2026-12-16T17:00:00Z", words))
    }

    @Test
    fun aTaskDueTomorrowOrYesterdaySaysSo() {
        assertEquals("Due Tomorrow", dueWords(0, "2026-12-17T09:00:00Z", words))
        assertEquals("Due Yesterday", dueWords(0, "2026-12-15T09:00:00Z", words))
    }

    @Test
    fun aLaterDaySaysTheWeekdayDayAndMonth() {
        assertEquals("Due Sun 20 Dec", dueWords(0, "2026-12-20T09:00:00Z", words))
    }

    @Test
    fun aLateTaskStillSaysHowLate() {
        assertEquals("3 days overdue", dueWords(3, "2026-12-13T09:00:00Z", words))
    }
}
