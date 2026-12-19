package app.notesmcp.android.ui.feature

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.model.DayCount
import app.notesmcp.android.domain.model.Insights
import app.notesmcp.android.domain.model.ProjectStat
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.insights.insightsRows
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Insights draws a section only when it has something to show, and never past the edge of a phone. */
@RunWith(AndroidJUnit4::class)
class InsightsRowsTest {
    @get:Rule
    val rule = createComposeRule()

    private fun show(insights: Insights, onOpenProject: (String) -> Unit = {}) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) {
            Box(Modifier.width(360.dp)) { LazyColumn { insightsRows(insights, onOpenProject) } }
        }
    }

    @Test
    fun aProjectRowOpensItsProjectAndATileIsOneStop() {
        var opened: String? = null
        val api = ProjectStat("a1", "Data › API", open = 1, done = 1, total = 2)
        show(Insights(total = 2, open = 1, done = 1, byProject = listOf(api), days = emptyList())) { opened = it }
        rule.onNodeWithText("Data › API").performClick()
        assertEquals("a1", opened)
        rule.onNode(hasText("Total") and hasText("2")).assertExists()
    }

    @Test
    fun anEmptyWorkspaceShowsTheTotalsAndNoEmptySections() {
        show(Insights(total = 0, open = 0, done = 0, byProject = emptyList(), days = emptyList()))
        rule.onNodeWithText("Total").assertExists()
        rule.onNodeWithText("Open work by project").assertDoesNotExist()
        rule.onNodeWithText("Created vs done", substring = true).assertDoesNotExist()
    }

    @Test
    fun aWorkspaceWithWorkShowsItsSectionsWithinThePhoneWidth() {
        val project =
            ProjectStat("p1", "API reliability for the third quarter of the year", open = 3, done = 9, total = 12)
        show(
            Insights(
                total = 12,
                open = 3,
                done = 9,
                byProject = listOf(project),
                days = listOf(DayCount("2026-11-30", 2, 1))
            )
        )
        rule.onNodeWithText("Open work by project").assertExists()
        rule.onNodeWithText("Created vs done", substring = true).assertExists()
        val widthPx = 360 * rule.density.density
        assertTrue(rule.onRoot().fetchSemanticsNode().boundsInRoot.right <= widthPx + 1f)
    }
}
