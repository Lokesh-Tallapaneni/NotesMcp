package app.notesmcp.android.ui.feature.lists

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.format.ChangeLine
import app.notesmcp.android.domain.model.ChangeEntry
import app.notesmcp.android.ui.common.LocalRowToday
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Activity reads as the web's: a heading per day, and each change with its time rather than its date. */
@RunWith(AndroidJUnit4::class)
class ActivityDayGroupsTest {
    @get:Rule
    val rule = createComposeRule()

    private val today = LocalDate.of(2026, 12, 16)

    private fun at(day: LocalDate) = day.atTime(LocalTime.of(9, 5)).atOffset(ZoneOffset.UTC).toString()

    private fun change(id: Long, title: String, day: LocalDate) = ChangeEntry(
        id = id,
        itemId = "i$id",
        itemTitle = title,
        source = "local",
        op = "add_item",
        actor = "phone",
        at = at(day),
        diff = emptyList(),
        isAgent = false,
        review = null,
        refused = false,
        needed = null
    )

    private fun count(text: String) =
        rule.onAllNodesWithText(text, substring = true, useUnmergedTree = true).fetchSemanticsNodes().size

    @Test
    fun changesSitUnderTheirDayAndShowTheirTime() {
        val lines = listOf(change(2, "Call Sam", today), change(1, "Pay rent", today.minusDays(1)))
            .map(ChangeLine::Single)
        rule.setContent {
            CompositionLocalProvider(LocalServerZone provides ZoneOffset.UTC, LocalRowToday provides today) {
                AppTheme(dark = false, reduceMotion = true) { LazyColumn { activityRows(lines, ZoneOffset.UTC) {} } }
            }
        }
        rule.onNodeWithText("Today").assertExists()
        rule.onNodeWithText("Yesterday").assertExists()
        val time = DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(Locale.getDefault())
            .format(LocalTime.of(9, 5))
        assertEquals(2, count(time))
        assertEquals(0, count(DateTimeFormatter.ofPattern("MMM d", Locale.getDefault()).format(today)))
    }
}
