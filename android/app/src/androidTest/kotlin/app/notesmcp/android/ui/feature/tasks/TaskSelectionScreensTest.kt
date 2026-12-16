package app.notesmcp.android.ui.feature.tasks

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.domain.edit.ItemAction
import app.notesmcp.android.domain.model.InboxTasks
import app.notesmcp.android.domain.model.ProjectSummary
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.Upcoming
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.inbox.inboxTaskRows
import app.notesmcp.android.ui.feature.item.ClockContext
import app.notesmcp.android.ui.feature.upcoming.upcomingRows
import java.time.Instant
import java.time.ZoneOffset
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Inbox, Upcoming and project lists select like Tasks and Today, and the bar fits one line over any header. */
@RunWith(AndroidJUnit4::class)
class TaskSelectionScreensTest {
    @get:Rule
    val rule = createComposeRule()

    private val events = mutableListOf<BatchEvent>()
    private val opened = mutableListOf<String>()

    private fun task(id: String, title: String) = TaskSummary(
        id = id,
        title = title,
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

    private val inbox = InboxTasks(listOf(task("a", "Pay rent"), task("b", "Renew passport")), total = 2, more = false)

    private fun selection(selected: Set<String> = emptySet()) =
        RowSelection(BatchUiState(canWrite = true, selected = selected), { events += it }, {})

    private fun show(content: @androidx.compose.runtime.Composable () -> Unit) = rule.setContent {
        AppTheme(dark = false, reduceMotion = true) { content() }
    }

    @Test
    fun aLongPressOnAnInboxTaskSelectsIt() {
        show { LazyColumn { inboxTaskRows(inbox, { opened += it }, selection()) } }
        rule.onNodeWithText("Pay rent").performTouchInput { longClick() }
        assertEquals(listOf<BatchEvent>(BatchEvent.Toggle("a")), events)
    }

    @Test
    fun whileSelectingATapAddsTheTaskInsteadOfOpeningIt() {
        show { LazyColumn { inboxTaskRows(inbox, { opened += it }, selection(setOf("a"))) } }
        rule.onNodeWithText("Renew passport").performClick()
        assertEquals(listOf<BatchEvent>(BatchEvent.Toggle("b")), events)
        assertEquals(emptyList<String>(), opened)
    }

    @Test
    fun anUpcomingTaskSelectsOnALongPressToo() {
        val upcoming = Upcoming(overdue = listOf(task("c", "File taxes")), days = emptyList(), later = emptyList())
        show { LazyColumn { upcomingRows(upcoming, "Overdue", "Later", { it.toString() }, {}, selection()) } }
        rule.onNodeWithText("File taxes").performTouchInput { longClick() }
        assertEquals(listOf<BatchEvent>(BatchEvent.Toggle("c")), events)
    }

    @Test
    fun overACompactHeaderEveryActionAndClearStayOnScreen() {
        show {
            Box(Modifier.width(360.dp)) {
                SelectionHeader(BatchUiState(canWrite = true, selected = setOf("a", "b")), {}, {}) {
                    PageHeader("Inbox")
                }
            }
        }
        rule.onNodeWithText("2 selected").assertIsDisplayed()
        listOf("Clear selection", "Complete", "Set due date", "Move to project", "More actions").forEach {
            rule.onNodeWithContentDescription(it).assertIsDisplayed()
        }
    }

    @Test
    fun moreOffersSelectAllForEveryTaskShown() {
        val state = BatchUiState(canWrite = true, selected = setOf("a"))
        show { BatchSheets(BatchSheet.MORE, clock, {}, { events += it }, state, allIds = listOf("a", "b", "c")) }
        rule.onNodeWithText("Select all 3").performClick()
        assertEquals(listOf<BatchEvent>(BatchEvent.SelectAll(listOf("a", "b", "c"))), events)
    }

    @Test
    fun moveToProjectNamesTheProjectByItsPath() {
        val projects = listOf(ProjectSummary("p1", "Data", false), ProjectSummary("p2", "API", false, parentId = "p1"))
        show {
            BatchSheets(BatchSheet.MOVE, clock, {}, { events += it }, BatchUiState(canWrite = true), projects)
        }
        rule.onNodeWithText("Data / API").performClick()
        assertEquals(
            listOf<BatchEvent>(BatchEvent.RunOnSelection(ItemAction.MoveToProject("p2"), target = "Data / API")),
            events
        )
    }

    @Test
    fun aMoveSaysWhereOneTaskWent() {
        show {
            BatchToast(
                BatchNotice.Done(
                    1,
                    1,
                    ItemAction.MoveToProject("p2"),
                    title = "Pay rent",
                    target = "Data / API"
                ),
                {
                }
            )
        }
        rule.onNodeWithText("Moved to Data / API: Pay rent").assertIsDisplayed()
    }

    @Test
    fun aMoveOfSeveralCountsThem() {
        show { BatchToast(BatchNotice.Done(1, 3, ItemAction.MoveToProject("p2"), target = "Data / API"), {}) }
        rule.onNodeWithText("Moved 3 items to Data / API").assertIsDisplayed()
    }

    @Test
    fun aDueDateNamesTheTaskOrCountsThem() {
        show { BatchToast(BatchNotice.Done(1, 3, ItemAction.SetDue("2026-12-16T00:00:00Z")), {}) }
        rule.onNodeWithText("Due date set on 3 items").assertIsDisplayed()
    }

    private val clock = ClockContext(Instant.parse("2026-12-15T09:00:00Z"), ZoneOffset.UTC)
}
