package app.notesmcp.android.ui.feature

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.test.ext.junit.runners.AndroidJUnit4
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.model.TaskSummary
import app.notesmcp.android.domain.task.SectionKey
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskSection
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.domain.task.TaskTotals
import app.notesmcp.android.ui.common.LocalOpenSearch
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.feature.tasks.TabCount
import app.notesmcp.android.ui.feature.tasks.TasksScreen
import app.notesmcp.android.ui.feature.tasks.TasksUiEvent
import app.notesmcp.android.ui.feature.tasks.TasksUiState
import app.notesmcp.android.ui.feature.today.TodayScreen
import app.notesmcp.android.ui.feature.today.TodayUiEvent
import app.notesmcp.android.ui.feature.today.TodayUiState
import java.time.LocalDate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ListScreensTest {
    @get:Rule
    val rule = createComposeRule()

    private val todayEvents = mutableListOf<TodayUiEvent>()
    private val tasksEvents = mutableListOf<TasksUiEvent>()
    private val day = LocalDate.of(2026, 11, 14)

    private fun task(
        id: String,
        title: String,
        status: TaskStatus = TaskStatus.OPEN,
        daysOverdue: Int = 0,
        pending: Boolean = false
    ) = TaskSummary(
        id = id,
        title = title,
        status = status,
        daysOverdue = daysOverdue,
        dueAt = null,
        done = false,
        projectName = "Payments",
        source = "local",
        tags = listOf("backend"),
        priority = null,
        waitingOn = 0,
        holdsUp = 0,
        pending = pending
    )

    private fun today(state: TodayUiState) =
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { TodayScreen(state, onEvent = { todayEvents += it }) }
        }

    private fun tasks(state: TasksUiState) =
        rule.setContent {
            AppTheme(dark = false, reduceMotion = true) { TasksScreen(state, onEvent = { tasksEvents += it }) }
        }

    private fun todayContent(error: AppError? = null) = TodayUiState.Content(
        date = day,
        actNow = listOf(task("a", "Reconcile refunds", TaskStatus.OVERDUE, daysOverdue = 5)),
        holdingUp = listOf(task("b", "Load test")),
        backFromSnooze = emptyList(),
        freshness = Freshness.MinutesAgo(3),
        refreshing = false,
        refreshError = error
    )

    private fun tasksContent(
        rows: List<TaskSummary>,
        query: TaskQuery = TaskQuery(),
        hasAny: Boolean = rows.isNotEmpty()
    ) = TasksUiState.Content(
        sections = listOf(TaskSection(SectionKey.Everything, rows)),
        totals = TaskTotals(rows.count { !it.done }, 0),
        tabs = TaskTab.entries.map { TabCount(it, rows.size) },
        query = query,
        rows = rows,
        hasAnyTasks = hasAny,
        freshness = Freshness.MinutesAgo(3),
        refreshing = false,
        refreshError = null
    )

    @Test
    fun todayLoadingIsAnnouncedAndShowsTheTitle() {
        today(TodayUiState.Loading)
        rule.onNodeWithText("Today").assertIsDisplayed()
        rule.onNodeWithContentDescription("Loading").assertIsDisplayed()
    }

    @Test
    fun todayErrorOffersTryAgain() {
        today(TodayUiState.Error(AppError.Offline))
        rule.onNodeWithText("Could not load this").assertIsDisplayed()
        rule.onNodeWithText("You're offline and nothing has been saved yet.").assertIsDisplayed()
        rule.onNodeWithText("Try again").performClick()
        assertEquals(listOf<TodayUiEvent>(TodayUiEvent.Refresh), todayEvents)
    }

    @Test
    fun todayEmptyHasItsOwnWords() {
        today(TodayUiState.Empty(day, Freshness.JustNow, refreshing = false))
        rule.onNodeWithText("Nothing to do today").assertIsDisplayed()
        rule.onNodeWithText("Saturday 14 November").assertIsDisplayed()
    }

    @Test
    fun todayShowsGroupsWithWordsNotJustColour() {
        today(todayContent())
        rule.onNodeWithText("Overdue").assertIsDisplayed()
        // Nothing is due today here, so its heading is not drawn.
        rule.onNodeWithText("Due today").assertDoesNotExist()
        rule.onNodeWithText("1").assertIsDisplayed()
        rule.onNodeWithText("Reconcile refunds").assertIsDisplayed()
        rule.onNodeWithText("5 days overdue", substring = true).assertIsDisplayed()
        rule.onNodeWithText("Holding things up").assertIsDisplayed()
        rule.onNodeWithText("Rest of this week").assertDoesNotExist()
        // Nothing is due in the next seven days here, so the link to Upcoming is not drawn.
        rule.onNodeWithText("See upcoming", substring = true).assertDoesNotExist()
        rule.onNodeWithText("Updated 3 min ago").assertIsDisplayed()
        rule.onNodeWithText("Back from snooze").assertDoesNotExist()
    }

    @Test
    fun whatIsDueTodayComesBeforeWhatIsLate() {
        val late = task("a", "Reconcile refunds", TaskStatus.OVERDUE, daysOverdue = 5)
        today(todayContent().copy(actNow = listOf(late, task("c", "Call Sam"))))
        val due = rule.onNodeWithText("Due today").fetchSemanticsNode().boundsInRoot.top
        val overdue = rule.onNodeWithText("Overdue").fetchSemanticsNode().boundsInRoot.top
        assertTrue("$due < $overdue", due < overdue)
    }

    @Test
    fun todayShowsAnInlineErrorWithRetry() {
        today(todayContent(AppError.RateLimited(20)))
        rule.onNodeWithText("Too many requests. Try again in 20 s.").assertIsDisplayed()
        rule.onNodeWithText("Retry").performClick()
        assertEquals(listOf<TodayUiEvent>(TodayUiEvent.Refresh), todayEvents)
    }

    @Test
    fun tasksErrorOffersTryAgain() {
        tasks(TasksUiState.Error(AppError.ServerTrouble(503)))
        rule.onNodeWithText("Tasks").assertIsDisplayed()
        rule.onNodeWithText("The server had a problem. Try again in a moment.").assertIsDisplayed()
        rule.onNodeWithText("Try again").performClick()
        assertEquals(listOf<TasksUiEvent>(TasksUiEvent.Refresh), tasksEvents)
    }

    @Test
    fun tasksShowsTotalsTabsAndRows() {
        tasks(tasksContent(listOf(task("a", "Collect evidence"), task("b", "Pick an icon"))))
        rule.onNodeWithText("2 open · 0 done").assertIsDisplayed()
        rule.onNodeWithText("All open").assertIsDisplayed()
        rule.onNodeWithText("Overdue").assertIsDisplayed()
        rule.onNodeWithText("Collect evidence").assertIsDisplayed()
        rule.onNodeWithText("Pick an icon").assertIsDisplayed()
    }

    @Test
    fun tappingATabSendsItsEvent() {
        tasks(tasksContent(listOf(task("a", "A"))))
        rule.onNodeWithText("Waiting", substring = true).performClick()
        assertEquals(listOf<TasksUiEvent>(TasksUiEvent.SelectTab(TaskTab.WAITING)), tasksEvents)
    }

    @Test
    fun theMagnifierOpensSearchAsOnEveryOtherScreen() {
        var opened = 0
        rule.setContent {
            CompositionLocalProvider(LocalOpenSearch provides { opened++ }) {
                AppTheme(dark = false, reduceMotion = true) {
                    TasksScreen(tasksContent(listOf(task("a", "A"))), onEvent = { tasksEvents += it })
                }
            }
        }
        rule.onNodeWithContentDescription("Search").performClick()
        assertEquals(1, opened)
        rule.onNodeWithText("Filter by title, #tag or project").assertDoesNotExist()
    }

    @Test
    fun theFilterFieldIsBehindTheFunnel() {
        tasks(tasksContent(listOf(task("a", "A"))))
        rule.onNodeWithText("Filter by title, #tag or project").assertDoesNotExist()
        rule.onNodeWithText("Show done").assertDoesNotExist()
        rule.onNodeWithContentDescription("Filter tasks").performClick()
        rule.onNodeWithText("Filter by title, #tag or project").assertIsDisplayed()
    }

    @Test
    fun typingInTheFilterSendsText() {
        tasks(tasksContent(listOf(task("a", "A"))))
        rule.onNodeWithContentDescription("Filter tasks").performClick()
        rule.onNodeWithText("Filter by title, #tag or project").performTextInput("pay")
        // A soft keyboard may report the same text twice (a selection or composition change); the view model keeps
        // the text in a StateFlow, so a repeat changes nothing and only the distinct values matter.
        assertEquals(listOf<TasksUiEvent>(TasksUiEvent.FilterChanged("pay")), tasksEvents.distinct())
    }

    @Test
    fun noMatchIsDifferentFromNoTasks() {
        tasks(tasksContent(emptyList(), TaskQuery(text = "zzz"), hasAny = true))
        rule.onNodeWithText("No tasks here").assertIsDisplayed()
        rule.onNodeWithText("Nothing matches this view.").assertIsDisplayed()
    }

    @Test
    fun aServerWithNoTasksSaysSo() {
        tasks(tasksContent(emptyList(), hasAny = false))
        rule.onNodeWithText("No tasks yet").assertIsDisplayed()
    }

    @Test
    fun aCutListSaysItsOpenCountIsALowerBound() {
        tasks(tasksContent(listOf(task("a", "A"), task("b", "B"))).copy(truncated = true))
        rule.onNodeWithText("2+ open · 0 done").assertIsDisplayed()
    }

    @Test
    fun theCutOffNoticeSitsBelowTheRowsSoFilteringNeverMovesThem() {
        tasks(tasksContent(listOf(task("a", "A"), task("b", "B"))).copy(truncated = true))
        val lastRow = rule.onNodeWithText("B").fetchSemanticsNode().boundsInRoot
        val notice = rule.onNodeWithText("Showing part of your tasks", substring = true)
            .fetchSemanticsNode().boundsInRoot
        assertTrue(notice.top >= lastRow.bottom)
    }

    @Test
    fun aPendingTaskIsMarked() {
        tasks(tasksContent(listOf(task("a", "Typed offline", pending = true))))
        rule.onNodeWithText("Pending").assertIsDisplayed()
    }
}
