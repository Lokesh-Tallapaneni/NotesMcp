package app.notesmcp.android.ui.feature.tasks

import androidx.lifecycle.SavedStateHandle
import app.notesmcp.android.FIXED_NOW
import app.notesmcp.android.FixedClock
import app.notesmcp.android.OFFLINE
import app.notesmcp.android.Scenario
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.model.TaskStatus
import app.notesmcp.android.domain.task.TaskGroup
import app.notesmcp.android.domain.task.TaskListLimits
import app.notesmcp.android.domain.task.TaskOrder
import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskSearchPage
import app.notesmcp.android.domain.task.TaskServerQuery
import app.notesmcp.android.domain.task.TaskTab
import app.notesmcp.android.task
import java.time.Duration
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class TasksViewModelTest {
    private val scenario = Scenario()
    private lateinit var viewModel: TasksViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(StandardTestDispatcher())
        viewModel = TasksViewModel(scenario.tasks, scenario.scheduler, FixedClock(), serverTimezone = { null })
        scenario.tasks.tasks.value = listOf(
            task(
                "a",
                "Reconcile refunds",
                TaskStatus.OVERDUE,
                "2026-11-08T17:00:00+00:00",
                project = "Payments",
                tags = listOf("backend")
            ),
            task("b", "Ship screenshots", TaskStatus.OPEN, "2026-11-13T17:00:00+00:00", project = "Launch"),
            task("c", "Load test", TaskStatus.WAITING),
            task("d", "Old chore", TaskStatus.DONE, done = true)
        )
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `a tick within the day redoes only Updated, not the filtered rows`() = runTest {
        val clock = FixedClock()
        viewModel = TasksViewModel(scenario.tasks, scenario.scheduler, clock, serverTimezone = { null })
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        val before = state() as TasksUiState.Content
        clock.now = clock.now.plus(Duration.ofMinutes(5))
        advanceTimeBy(Duration.ofMinutes(1).toMillis())
        runCurrent()
        val after = state() as TasksUiState.Content
        assertSame(before.rows, after.rows)
        assertNotEquals(before.freshness, after.freshness)
    }

    private fun TestScope.observe(): () -> TasksUiState {
        viewModel.state.onEach { }.launchIn(backgroundScope)
        runCurrent()
        return { viewModel.state.value }
    }

    private fun content(state: () -> TasksUiState) = state() as TasksUiState.Content

    @Test
    fun `loading until the first sync`() = runTest {
        val state = observe()
        assertEquals(TasksUiState.Loading, state())
    }

    @Test
    fun `first refresh failing with nothing saved is an error`() = runTest {
        scenario.tasks.refreshResult = OFFLINE
        val state = observe()
        viewModel.onEvent(TasksUiEvent.Refresh)
        runCurrent()
        assertEquals(TasksUiState.Error(AppError.Offline), state())
    }

    @Test
    fun `shows open tasks with totals and tab counts`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        val shown = content(state)
        assertEquals(listOf("a", "b", "c"), shown.rows.map { it.id })
        assertEquals(3, shown.totals.open)
        assertEquals(1, shown.totals.done)
        assertEquals(1, shown.tabs.first { it.tab == TaskTab.OVERDUE }.count)
        assertTrue(shown.hasAnyTasks)
    }

    @Test
    fun `the tab, filter and switches survive the process being killed`() = runTest {
        val saved = SavedStateHandle()
        val first = TasksViewModel(scenario.tasks, scenario.scheduler, FixedClock(), { null }, saved)
        first.onEvent(TasksUiEvent.SelectTab(TaskTab.WAITING))
        first.onEvent(TasksUiEvent.FilterChanged("#backend"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + 1)
        first.onEvent(TasksUiEvent.ShowDoneChanged(true))
        first.onEvent(TasksUiEvent.GroupChanged(TaskGroup.PROJECT))
        first.onEvent(TasksUiEvent.OrderChanged(TaskOrder.DUE))
        first.onEvent(TasksUiEvent.MineChanged(true))
        runCurrent()
        val restored = savedQuery(SavedStateHandle(saved.keys().associateWith { saved.get<Any>(it) }))
        assertEquals(
            TaskQuery(TaskTab.WAITING, "#backend", true, TaskGroup.PROJECT, TaskOrder.DUE, mine = true),
            restored
        )
    }

    @Test
    fun `nothing saved, or a name this app does not know, gives the default view`() {
        assertEquals(TaskQuery(), savedQuery(SavedStateHandle()))
        assertEquals(TaskQuery(), savedQuery(SavedStateHandle(mapOf("tasks.tab" to "GONE", "tasks.group" to "x"))))
    }

    @Test
    fun `a list the server cut says so and counts done tasks from the server's total`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        scenario.tasks.limits.value = TaskListLimits(doneTotal = 2500, truncated = true)
        val shown = content(observe())
        assertTrue(shown.truncated)
        assertEquals(2500, shown.totals.done)
        assertEquals(3, shown.totals.open)
    }

    @Test
    fun `a whole list has no notice`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        scenario.tasks.limits.value = TaskListLimits(doneTotal = 1, truncated = false)
        val shown = content(observe())
        assertFalse(shown.truncated)
        assertEquals(1, shown.totals.done)
    }

    @Test
    fun `selecting a tab filters the list`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        viewModel.onEvent(TasksUiEvent.SelectTab(TaskTab.WAITING))
        runCurrent()
        assertEquals(listOf("c"), content(state).rows.map { it.id })
        viewModel.onEvent(TasksUiEvent.SelectTab(TaskTab.DUE_TODAY))
        runCurrent()
        assertEquals(listOf("b"), content(state).rows.map { it.id })
    }

    @Test
    fun `the filter box narrows by title tag or project`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        viewModel.onEvent(TasksUiEvent.FilterChanged("#backend"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + 1)
        runCurrent()
        assertEquals(listOf("a"), content(state).rows.map { it.id })
        viewModel.onEvent(TasksUiEvent.FilterChanged("launch"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + 1)
        runCurrent()
        assertEquals(listOf("b"), content(state).rows.map { it.id })
    }

    @Test
    fun `show done adds the done task`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        viewModel.onEvent(TasksUiEvent.ShowDoneChanged(true))
        runCurrent()
        assertEquals(listOf("a", "b", "c", "d"), content(state).rows.map { it.id })
    }

    @Test
    fun `no match is different from no tasks`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        viewModel.onEvent(TasksUiEvent.FilterChanged("zzz"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + 1)
        runCurrent()
        assertTrue(content(state).rows.isEmpty())
        assertTrue(content(state).hasAnyTasks)
        scenario.tasks.tasks.value = emptyList()
        runCurrent()
        assertFalse(content(state).hasAnyTasks)
    }

    @Test
    fun `the tab and filter survive a refresh`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        viewModel.onEvent(TasksUiEvent.SelectTab(TaskTab.WAITING))
        viewModel.onEvent(TasksUiEvent.Refresh)
        runCurrent()
        assertEquals(TaskTab.WAITING, content(state).query.tab)
    }

    @Test
    fun `a failed refresh keeps the rows`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        scenario.tasks.refreshResult = AppResult.Failure(AppError.RateLimited(20))
        viewModel.onEvent(TasksUiEvent.Refresh)
        runCurrent()
        assertEquals(3, content(state).rows.size)
        assertEquals(AppError.RateLimited(20), content(state).refreshError)
        scenario.tasks.refreshResult = OFFLINE
        viewModel.onEvent(TasksUiEvent.Refresh)
        runCurrent()
        assertEquals(null, content(state).refreshError)
    }

    @Test
    fun `fast typing shows each character at once but filters the rows only after the pause`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        val before = content(state).rows.map { it.id }
        viewModel.onEvent(TasksUiEvent.FilterChanged("#back"))
        viewModel.onEvent(TasksUiEvent.FilterChanged("#backend"))
        runCurrent()
        assertEquals("#backend", viewModel.filterText.value)
        assertEquals(before, content(state).rows.map { it.id })
        advanceTimeBy(FILTER_DEBOUNCE_MS + 1)
        runCurrent()
        assertEquals(listOf("a"), content(state).rows.map { it.id })
    }

    @Test
    fun `load more is offered only by a paging server with open tasks left`() {
        val tasks = scenario.tasks.tasks.value.ifEmpty { listOf() }
        val open = tasks.count { !it.done && !it.pending }
        assertEquals(0, moreLeft(tasks, null))
        assertEquals(0, moreLeft(tasks, TaskListLimits(0, truncated = true)))
        assertEquals(10, moreLeft(tasks, TaskListLimits(0, true, openTotal = open + 10, moreOpen = true)))
        assertEquals(0, moreLeft(tasks, TaskListLimits(0, false, openTotal = open + 10, moreOpen = false)))
    }

    @Test
    fun `load more asks the repository for the next page`() = runTest {
        viewModel.onEvent(TasksUiEvent.LoadMore)
        runCurrent()
        assertEquals(1, scenario.tasks.loadMoreCount)
    }

    @Test
    fun `on a list cut off at the page size a tab asks the server for its own tasks`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        scenario.tasks.limits.value = TaskListLimits(
            doneTotal = 0,
            truncated = true,
            tabCounts = mapOf(TaskTab.ALL_OPEN to 7892, TaskTab.OVERDUE to 947),
            openTotal = 7892,
            moreOpen = true
        )
        val late = scenario.tasks.tasks.value.first().copy(
            id = "late",
            status = TaskStatus.OVERDUE,
            dueAt = "2026-01-01T09:00:00Z"
        )
        scenario.tasks.searchResult = AppResult.Success(
            TaskSearchPage(
                "",
                listOf(late),
                total = 947,
                tabCounts = emptyMap(),
                nextCursor = "p2",
                tab = TaskTab.OVERDUE
            )
        )
        val state = observe()
        viewModel.onEvent(TasksUiEvent.SelectTab(TaskTab.OVERDUE))
        runCurrent()
        assertEquals(listOf(TaskServerQuery("", TaskTab.OVERDUE)), scenario.tasks.asks)
        // The saved overdue row stays first; the server's rows the phone does not hold follow it.
        assertEquals(listOf("a", "late"), content(state).rows.map { it.id })
        // The tab's own list is the server's: the notice about the cut-off saved list does not apply.
        assertEquals(false, content(state).truncated)
        assertEquals(945, content(state).moreLeft)
    }

    @Test
    fun `a list the phone holds whole is filtered on the phone without asking the server`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        scenario.tasks.limits.value = TaskListLimits(doneTotal = 0, truncated = false)
        observe()
        viewModel.onEvent(TasksUiEvent.SelectTab(TaskTab.OVERDUE))
        runCurrent()
        assertEquals(emptyList<TaskServerQuery>(), scenario.tasks.asks)
    }

    @Test
    fun `filter text is matched on the server, which also gives the tab counts`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val far = scenario.tasks.tasks.value.first().copy(id = "far", title = "Ledger far away")
        scenario.tasks.searchResult = AppResult.Success(
            TaskSearchPage(
                "ledger",
                listOf(far),
                total = 1,
                tabCounts = mapOf(TaskTab.ALL_OPEN to 1),
                nextCursor = null
            )
        )
        val state = observe()
        viewModel.onEvent(TasksUiEvent.FilterChanged("ledger"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + 1)
        runCurrent()
        // The loaded rows are filtered at once; the server is asked only after the longer settle.
        assertEquals(emptyList<String>(), scenario.tasks.searches)
        assertEquals(emptyList<String>(), content(state).rows.map { it.id })
        advanceTimeBy(SERVER_SETTLE_MS + 1)
        runCurrent()
        assertEquals(listOf("ledger"), scenario.tasks.searches)
        assertEquals(listOf("far"), content(state).rows.map { it.id })
        assertEquals(1, content(state).tabs.first { it.tab == TaskTab.ALL_OPEN }.count)
    }

    private fun ledgerPage(vararg rows: app.notesmcp.android.domain.model.TaskSummary) = AppResult.Success(
        TaskSearchPage("ledger", rows.toList(), total = rows.size, tabCounts = emptyMap(), nextCursor = null)
    )

    private fun TestScope.filterOnACutList(): () -> TasksUiState {
        scenario.tasks.updated.value = FIXED_NOW
        scenario.tasks.limits.value = TaskListLimits(doneTotal = 0, truncated = true, openTotal = 7944, moreOpen = true)
        val state = observe()
        viewModel.onEvent(TasksUiEvent.FilterChanged("ledger"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + SERVER_SETTLE_MS + 2)
        runCurrent()
        return state
    }

    @Test
    fun `a task changed from the list is read again, so a row only the server matched does not stay open`() =
        runTest {
            val far = scenario.tasks.tasks.value.first().copy(id = "far", title = "Ledger far away")
            scenario.tasks.searchResult = ledgerPage(far)
            val state = filterOnACutList()
            assertEquals(listOf("far"), content(state).rows.map { it.id })
            // Swiped done: the server no longer lists it among open matches.
            scenario.tasks.searchResult = ledgerPage()
            viewModel.onEvent(TasksUiEvent.TasksChanged)
            runCurrent()
            assertEquals(listOf("ledger", "ledger"), scenario.tasks.searches)
            assertEquals(emptyList<String>(), content(state).rows.map { it.id })
        }

    @Test
    fun `a server answer with nothing more to read offers no load more and no cut-off notice`() = runTest {
        val far = scenario.tasks.tasks.value.first().copy(id = "far", title = "Ledger far away")
        scenario.tasks.searchResult = ledgerPage(far)
        val state = filterOnACutList()
        assertEquals(0, content(state).moreLeft)
        assertFalse(content(state).truncated)
    }

    @Test
    fun `offline the filter falls back to the saved rows`() = runTest {
        scenario.tasks.updated.value = FIXED_NOW
        val state = observe()
        viewModel.onEvent(TasksUiEvent.FilterChanged("#backend"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + 1)
        runCurrent()
        assertEquals(listOf("a"), content(state).rows.map { it.id })
    }

    @Test
    fun `the search icon is not left dimmed when the filter is cleared mid request`() = runTest {
        val hanging = object : app.notesmcp.android.data.repository.TaskRepository by scenario.tasks {
            override suspend fun search(
                asked: TaskServerQuery,
                includeDone: Boolean,
                previous: TaskSearchPage?
            ): AppResult<TaskSearchPage> = kotlinx.coroutines.awaitCancellation()
        }
        val slow = TasksViewModel(hanging, scenario.scheduler, FixedClock(), serverTimezone = { null })
        slow.state.onEach { }.launchIn(backgroundScope)
        slow.searchingAll.onEach { }.launchIn(backgroundScope)
        runCurrent()
        slow.onEvent(TasksUiEvent.FilterChanged("abc"))
        advanceTimeBy(FILTER_DEBOUNCE_MS + SERVER_SETTLE_MS + 5)
        runCurrent()
        assertTrue(slow.searchingAll.value)
        slow.onEvent(TasksUiEvent.FilterChanged(""))
        advanceTimeBy(FILTER_DEBOUNCE_MS + 5)
        runCurrent()
        assertFalse(slow.searchingAll.value)
    }
}
