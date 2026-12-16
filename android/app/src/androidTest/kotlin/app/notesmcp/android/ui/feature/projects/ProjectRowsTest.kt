package app.notesmcp.android.ui.feature.projects

import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.ProjectNextDue
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.ui.common.LocalRowToday
import app.notesmcp.android.ui.common.LocalServerZone
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ProjectRowsTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(project: ProjectSummary) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            CompositionLocalProvider(
                LocalServerZone provides ZoneId.of("Asia/Kolkata"),
                // A fixed today, so "Due Sat 20 Mar" never turns into "Due Tomorrow" when the calendar gets there.
                LocalRowToday provides LocalDate.of(2026, 12, 16)
            ) {
                LazyColumn { projectRows(listOf(project), available = true, onCatalog = {}, onCreate = {}) {} }
            }
        }
    }

    @Test
    fun aLateProjectSaysHowLateItsNextTaskIsFirstThenNamesIt() {
        show(
            ProjectSummary(
                "p1",
                "Payments",
                archived = false,
                openTasks = 9,
                nextDue = ProjectNextDue("t1", "Reconcile refunds", "2026-12-04T17:00:00+05:30", 7)
            )
        )
        rule.onNodeWithText("7 days overdue · 9 open · Next: Reconcile refunds", useUnmergedTree = true)
            .assertIsDisplayed()
    }

    @Test
    fun aProjectWhoseNextTaskIsNotLateSaysTheDayAndAPlainTitle() {
        show(
            ProjectSummary(
                "p1",
                "Ledger",
                archived = false,
                openTasks = 1,
                nextDue = ProjectNextDue("t1", "Ship [ledger](https://x.example)", "2027-03-20T17:00:00+05:30", 0)
            )
        )
        rule.onNodeWithText("Due Sat 20 Mar · 1 open · Next: Ship ledger", useUnmergedTree = true).assertIsDisplayed()
    }
}
