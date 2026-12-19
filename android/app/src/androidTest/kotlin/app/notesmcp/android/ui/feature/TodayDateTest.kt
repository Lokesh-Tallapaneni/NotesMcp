package app.notesmcp.android.ui.feature

import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.ui.feature.today.todayDate
import java.time.LocalDate
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

/** Today's date line follows the phone's locale, not one fixed day-month order (MOB-008). */
@RunWith(AndroidJUnit4::class)
class TodayDateTest {
    private val day = LocalDate.of(2026, 12, 17)

    @Test
    fun usEnglishPutsTheMonthFirst() {
        assertEquals("Thursday, December 17", todayDate(day, Locale.US))
    }

    @Test
    fun britishEnglishPutsTheDayFirst() {
        assertEquals("Thursday 17 December", todayDate(day, Locale.UK))
    }
}
