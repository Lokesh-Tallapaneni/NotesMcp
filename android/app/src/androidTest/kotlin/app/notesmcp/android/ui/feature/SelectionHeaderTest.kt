package app.notesmcp.android.ui.feature

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.SectionKey
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskSection
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.domain.task.TaskTotals
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.tasks.BatchUiState
import app.notesmcp.android.ui.feature.tasks.TabCount
import app.notesmcp.android.ui.feature.tasks.TasksScreen
import app.notesmcp.android.ui.feature.tasks.TasksUiState
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Entering selection draws the bar over the header; the list below must not move (design A11). */
@RunWith(AndroidJUnit4::class)
class SelectionHeaderTest {
    @get:Rule
    val rule = createComposeRule()

    private val row = TaskSummary(
        id = "a",
        title = "Reconcile refunds",
        status = TaskStatus.OPEN,
        daysOverdue = 0,
        dueAt = null,
        done = false,
        projectName = null,
        source = "local",
        tags = emptyList(),
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = false
    )

    private val content = TasksUiState.Content(
        sections = listOf(TaskSection(SectionKey.Everything, listOf(row))),
        totals = TaskTotals(1, 0),
        tabs = TaskTab.entries.map { TabCount(it, 1) },
        query = TaskQuery(),
        rows = listOf(row),
        hasAnyTasks = true,
        freshness = Freshness.JustNow,
        refreshing = false,
        refreshError = null
    )

    @Test
    fun selectingARowDoesNotMoveTheList() {
        var batch by mutableStateOf(BatchUiState(canWrite = true))
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { TasksScreen(content, onEvent = {}, batch = batch) }
        }
        val before = rule.onNodeWithText("Reconcile refunds").getUnclippedBoundsInRoot().top
        batch = BatchUiState(canWrite = true, selected = setOf("a"))
        rule.waitForIdle()
        rule.onNodeWithText("1 selected").assertIsDisplayed()
        assertEquals(before, rule.onNodeWithText("Reconcile refunds").getUnclippedBoundsInRoot().top)
    }
}
