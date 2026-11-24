package app.notesmcp.android.ui.common

import app.notesmcp.android.FIXED_NOW
import app.notesmcp.android.FixedClock
import app.notesmcp.android.OFFLINE
import app.notesmcp.android.Scenario
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.data.repository.Cached
import app.notesmcp.android.data.repository.FakeResource
import app.notesmcp.android.domain.freshness.Freshness
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ResourceViewModelTest {
    private val scenario = Scenario()
    private val resource = FakeResource<List<String>>()
    private lateinit var viewModel: ResourceViewModel<List<String>>

    @Before
    fun setUp() {
        Dispatchers.setMain(StandardTestDispatcher())
        viewModel = ResourceViewModel(resource, scenario.scheduler, FixedClock())
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    private fun TestScope.observe(): () -> ResourceState<List<String>> {
        viewModel.state.onEach { }.launchIn(backgroundScope)
        runCurrent()
        return { viewModel.state.value }
    }

    @Test
    fun `loading before anything is saved`() = runTest {
        assertEquals(ResourceState.Loading, observe()())
    }

    @Test
    fun `a failed first refresh with nothing saved is an error`() = runTest {
        resource.result = OFFLINE
        val state = observe()
        viewModel.refreshNow()
        runCurrent()
        assertEquals(ResourceState.Error(AppError.Offline), state())
    }

    @Test
    fun `saved data is shown with its age`() = runTest {
        resource.data.value = Cached(listOf("a"), FIXED_NOW)
        val content = observe()() as ResourceState.Content
        assertEquals(listOf("a"), content.value)
        assertEquals(Freshness.JustNow, content.freshness)
        assertNull(content.refreshError)
    }

    @Test
    fun `a failed refresh keeps the saved data and shows problems the banner does not cover`() = runTest {
        resource.data.value = Cached(listOf("a"), FIXED_NOW)
        val state = observe()
        resource.result = AppResult.Failure(AppError.BadResponse("x"))
        viewModel.refreshNow()
        runCurrent()
        val content = state() as ResourceState.Content
        assertEquals(listOf("a"), content.value)
        assertEquals(AppError.BadResponse("x"), content.refreshError)
    }

    @Test
    fun `offline and key problems are left to the top banner`() = runTest {
        resource.data.value = Cached(listOf("a"), FIXED_NOW)
        val state = observe()
        listOf(OFFLINE, AppResult.Failure(AppError.Unauthorized)).forEach {
            resource.result = it
            viewModel.refreshNow()
            runCurrent()
            assertNull((state() as ResourceState.Content).refreshError)
        }
    }

    @Test
    fun `a good refresh clears an earlier error`() = runTest {
        resource.data.value = Cached(listOf("a"), FIXED_NOW)
        val state = observe()
        resource.result = AppResult.Failure(AppError.BadResponse("x"))
        viewModel.refreshNow()
        runCurrent()
        resource.result = AppResult.Success(Unit)
        viewModel.refreshNow()
        runCurrent()
        assertNull((state() as ResourceState.Content).refreshError)
    }
}
