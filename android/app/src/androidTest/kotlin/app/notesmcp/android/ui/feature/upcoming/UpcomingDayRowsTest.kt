package app.notesmcp.android.ui.feature.upcoming

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.Upcoming
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** A row under a day heading leaves out the day it repeats; overdue rows and Later rows keep theirs. */
@RunWith(AndroidJUnit4::class)
class UpcomingDayRowsTest {
    @get:Rule
    val rule = createComposeRule()

    private fun dueOn(day: LocalDate) = day.atTime(LocalTime.NOON).atZone(ZoneId.systemDefault()).toInstant().toString()

    private fun task(id: String, title: String, day: LocalDate, status: TaskStatus = TaskStatus.OPEN, late: Int = 0) =
        TaskSummary(
            id = id,
            title = title,
            status = status,
            daysOverdue = late,
            dueAt = dueOn(day),
            done = false,
            projectName = "Payments revamp",
            source = "local",
            tags = emptyList(),
            priority = null,
            waitingOn = 0,
            holdsUp = 0,
            pending = false
        )

    @Test
    fun aDayGroupDoesNotRepeatItsDayOnEachRow() {
        val today = LocalDate.now()
        val upcoming = Upcoming(
            listOf(task("o", "Rotate the secret", today.minusDays(2), TaskStatus.OVERDUE, late = 2)),
            listOf(today to listOf(task("d", "Write the runbook", today))),
            listOf(task("l", "Renew the domain", today.plusDays(60)))
        )
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                LazyColumn { upcomingRows(upcoming, "Overdue", "Later", { "Today's heading" }, onOpen = {}) }
            }
        }
        assertEquals(0, rule.onAllNodesWithText("Due Today", substring = true).fetchSemanticsNodes().size)
        rule.onNodeWithText("2 days overdue", substring = true).assertExists()
        // Every row keeps the rest of its line (the project), the day row included.
        assertEquals(
            3,
            rule.onAllNodesWithText("Payments revamp", substring = true, useUnmergedTree = true)
                .fetchSemanticsNodes().size
        )
        assertEquals(1, rule.onAllNodesWithText("Due ", substring = true).fetchSemanticsNodes().size)
    }
}
