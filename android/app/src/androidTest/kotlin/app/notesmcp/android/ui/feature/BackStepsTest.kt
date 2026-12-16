package app.notesmcp.android.ui.feature

import androidx.activity.ComponentActivity
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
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
import app.notesmcp.android.ui.feature.tasks.BatchEvent
import app.notesmcp.android.ui.feature.tasks.BatchUiState
import app.notesmcp.android.ui.feature.tasks.TabCount
import app.notesmcp.android.ui.feature.tasks.TasksScreen
import app.notesmcp.android.ui.feature.tasks.TasksUiEvent
import app.notesmcp.android.ui.feature.tasks.TasksUiState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

private const val PLACEHOLDER = "Filter by title, #tag or project"

/** Back undoes what is open on a list first: a selection, then the filter field (design C38). */
@RunWith(AndroidJUnit4::class)
class BackStepsTest {
    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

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

    private fun content(query: String = "") = TasksUiState.Content(
        sections = listOf(TaskSection(SectionKey.Everything, listOf(row))),
        totals = TaskTotals(1, 0),
        tabs = TaskTab.entries.map { TabCount(it, 1) },
        query = TaskQuery(text = query),
        rows = listOf(row),
        hasAnyTasks = true,
        freshness = Freshness.JustNow,
        refreshing = false,
        refreshError = null
    )

    private fun pressBack() = rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }

    @Test
    fun backClearsASelectionBeforeAnythingElse() {
        val batches = mutableListOf<BatchEvent>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) {
                TasksScreen(
                    content("rent"),
                    onEvent = {},
                    batch = BatchUiState(canWrite = true, selected = setOf("a")),
                    onBatch = { batches += it }
                )
            }
        }
        pressBack()
        rule.waitForIdle()
        assertEquals(listOf<BatchEvent>(BatchEvent.ClearSelection), batches)
    }

    @Test
    fun backEmptiesAndClosesAFilterThatHoldsText() {
        val events = mutableListOf<TasksUiEvent>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { TasksScreen(content("rent"), onEvent = { events += it }) }
        }
        pressBack()
        rule.waitForIdle()
        assertEquals(listOf<TasksUiEvent>(TasksUiEvent.FilterChanged("")), events)
    }

    @Test
    fun backClosesAnEmptyFilterField() {
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { TasksScreen(content(), onEvent = {}) }
        }
        rule.onNodeWithContentDescription("Filter tasks").performClick()
        rule.onNodeWithText(PLACEHOLDER).assertExists()
        pressBack()
        rule.waitForIdle()
        assertTrue(rule.onAllNodes(hasText(PLACEHOLDER)).fetchSemanticsNodes().isEmpty())
    }

    @Test
    fun backEmptiesTextTypedBeforeTheListCaughtUpWithIt() {
        // The rows follow the typed text after a pause, so Back can come while the query is still empty; the text
        // would otherwise land after Back and open the filter again.
        val events = mutableListOf<TasksUiEvent>()
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { TasksScreen(content(), onEvent = { events += it }) }
        }
        rule.onNodeWithContentDescription("Filter tasks").performClick()
        rule.onNodeWithText(PLACEHOLDER).performTextInput("ren")
        pressBack()
        rule.waitForIdle()
        assertEquals(events.toString(), TasksUiEvent.FilterChanged(""), events.last())
    }
}
