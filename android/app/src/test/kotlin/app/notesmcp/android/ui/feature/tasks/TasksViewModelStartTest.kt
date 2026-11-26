package app.notesmcp.android.ui.feature.tasks

import app.notesmcp.android.FixedClock
import app.notesmcp.android.Scenario
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertNotNull
import org.junit.Before
import org.junit.Test

/** The app's main dispatcher runs a new collector at once, during the view model's construction. */
@OptIn(ExperimentalCoroutinesApi::class)
class TasksViewModelStartTest {
    @Before
    fun setUp() {
        Dispatchers.setMain(Dispatchers.Unconfined)
    }

    @After
    fun tearDown() {
        Dispatchers.resetMain()
    }

    @Test
    fun `it starts on an immediate main dispatcher`() {
        val scenario = Scenario()
        assertNotNull(TasksViewModel(scenario.tasks, scenario.scheduler, FixedClock(), { null }))
    }
}
