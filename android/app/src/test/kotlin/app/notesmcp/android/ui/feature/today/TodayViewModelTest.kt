package app.notesmcp.android.ui.feature.today

import app.notesmcp.android.FIXED_DAY
import app.notesmcp.android.FIXED_NOW
import app.notesmcp.android.FixedClock
import app.notesmcp.android.OFFLINE
import app.notesmcp.android.Scenario
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.domain.freshness.Freshness
import app.notesmcp.android.domain.model.TodayContent
import app.notesmcp.android.domain.model.TodayExtras
import app.notesmcp.android.domain.model.WeekNumbers
import app.notesmcp.android.task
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
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class TodayViewModelTest {
    private val scenario = Scenario()
    private lateinit var viewModel: TodayViewModel

    @Before
    fun setUp() {
        Dispatchers.setMain(StandardTestDispatcher())
        viewModel = TodayViewModel(scenario.today, scenario.scheduler, FixedClock())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun TestScope.observe(): () -> TodayUiState {
        viewModel.state.onEach { }.launchIn(backgroundScope)
        runCurrent()
        return { viewModel.state.value }
    }

    @Test
    fun `shows loading before anything has been saved`() = runTest {
        val state = observe()
        assertEquals(TodayUiState.Loading, state())
    }

    @Test
    fun `a failed first refresh with nothing saved is an error`() = runTest {
        scenario.today.refreshResult = OFFLINE
        val state = observe()
        viewModel.onEvent(TodayUiEvent.Refresh)
        runCurrent()
        assertEquals(TodayUiState.Error(AppError.Offline), state())
    }

    @Test
    fun `synced and empty shows the empty state`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        val state = observe()
        val shown = state() as TodayUiState.Empty
        assertEquals(FIXED_DAY, shown.date)
        assertEquals(Freshness.JustNow, shown.freshness)
    }

    @Test
    fun `saved groups are shown`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        scenario.today.content.value = TodayContent(
            FIXED_DAY,
            actNow = listOf(task("a")),
            holdingUp = listOf(task("b")),
            restOfWeek = listOf(task("c"), task("d")),
            backFromSnooze = emptyList()
        )
        val state = observe()
        val content = state() as TodayUiState.Content
        assertEquals(1, content.actNow.size)
        assertEquals(1, content.holdingUp.size)
        assertTrue(content.backFromSnooze.isEmpty())
        assertEquals(null, content.refreshError)
        // The rest of the week is not a list on Today; only its count, on the way to Upcoming.
        assertEquals(2, content.upcomingCount)
    }

    @Test
    fun `lists saved on an earlier day are marked and keep their extras`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        val extras = TodayExtras(emptyList(), emptyList(), WeekNumbers(1, 0, 0, 1), emptyList(), emptyList())
        scenario.today.content.value = TodayContent(
            FIXED_DAY.minusDays(1),
            listOf(task("a")),
            emptyList(),
            emptyList(),
            emptyList(),
            extras = extras,
            fromEarlierDay = true
        )
        val content = observe()() as TodayUiState.Content
        assertTrue(content.fromEarlierDay)
        assertEquals(FIXED_DAY.minusDays(1), content.date)
        assertEquals(extras, content.extras)
    }

    @Test
    fun `today's lists carry no earlier-day mark`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        scenario.today.content.value = TodayContent(FIXED_DAY, listOf(task("a")), emptyList(), emptyList(), emptyList())
        assertEquals(false, (observe()() as TodayUiState.Content).fromEarlierDay)
    }

    @Test
    fun `a failed refresh keeps the saved data and reports the error`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        scenario.today.content.value = TodayContent(FIXED_DAY, listOf(task("a")), emptyList(), emptyList(), emptyList())
        val state = observe()
        scenario.today.refreshResult = AppResult.Failure(AppError.RateLimited(30))
        viewModel.onEvent(TodayUiEvent.Refresh)
        runCurrent()
        val content = state() as TodayUiState.Content
        assertEquals(1, content.actNow.size)
        assertEquals(AppError.RateLimited(30), content.refreshError)
        assertEquals(false, content.refreshing)
    }

    @Test
    fun `a later good refresh clears the error`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        scenario.today.content.value = TodayContent(FIXED_DAY, listOf(task("a")), emptyList(), emptyList(), emptyList())
        val state = observe()
        scenario.today.refreshResult = AppResult.Failure(AppError.BadResponse("x"))
        viewModel.onEvent(TodayUiEvent.Refresh)
        runCurrent()
        scenario.today.refreshResult = AppResult.Success(Unit)
        viewModel.onEvent(TodayUiEvent.Refresh)
        runCurrent()
        assertEquals(null, (state() as TodayUiState.Content).refreshError)
    }

    @Test
    fun `errors the top banner already shows are not repeated inline`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        scenario.today.content.value = TodayContent(FIXED_DAY, listOf(task("a")), emptyList(), emptyList(), emptyList())
        val state = observe()
        listOf(
            OFFLINE,
            AppResult.Failure(AppError.Unauthorized),
            AppResult.Failure(AppError.ServerTrouble(502))
        ).forEach {
            scenario.today.refreshResult = it
            viewModel.onEvent(TodayUiEvent.Refresh)
            runCurrent()
            assertEquals(null, (state() as TodayUiState.Content).refreshError)
        }
    }

    @Test
    fun `the footer ages as time passes`() = runTest {
        scenario.today.updated.value = FIXED_NOW_FOR_TEST
        scenario.today.content.value = TodayContent(FIXED_DAY, listOf(task("a")), emptyList(), emptyList(), emptyList())
        val clock = FixedClock()
        viewModel = TodayViewModel(scenario.today, scenario.scheduler, clock)
        val state = observe()
        assertEquals(Freshness.JustNow, (state() as TodayUiState.Content).freshness)
        clock.now = clock.now.plusSeconds(5 * 60)
        advanceTimeBy(31_000)
        runCurrent()
        assertEquals(Freshness.MinutesAgo(5), (state() as TodayUiState.Content).freshness)
    }

    private companion object {
        val FIXED_NOW_FOR_TEST = FIXED_NOW
    }
}
