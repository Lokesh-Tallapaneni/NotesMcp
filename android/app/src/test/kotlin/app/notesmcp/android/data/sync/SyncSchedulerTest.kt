package app.notesmcp.android.data.sync

import app.notesmcp.android.Scenario
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class SyncSchedulerTest {
    private val scenario = Scenario()

    @Test
    fun `refreshes at once when online`() = runTest {
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TODAY) { } }
        runCurrent()
        assertEquals(1, scenario.today.refreshCount)
        assertEquals(1, scenario.counts.refreshCount)
    }

    @Test
    fun `today refreshes every minute and tasks every five`() = runTest {
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TODAY) { } }
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TASKS) { } }
        runCurrent()
        advanceTimeBy(60_001)
        assertEquals(2, scenario.today.refreshCount)
        assertEquals(1, scenario.tasks.refreshCount)
        advanceTimeBy(240_000)
        assertEquals(6, scenario.today.refreshCount)
        assertEquals(2, scenario.tasks.refreshCount)
    }

    @Test
    fun `does nothing while offline and refreshes straight away when back online`() = runTest {
        scenario.connectivity.state.value = ConnectionState.OFFLINE
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TODAY) { } }
        runCurrent()
        advanceTimeBy(120_000)
        assertEquals(0, scenario.today.refreshCount)
        scenario.connectivity.state.value = ConnectionState.ONLINE
        runCurrent()
        assertEquals(1, scenario.today.refreshCount)
    }

    @Test
    fun `pauses while the key is rejected and resumes after sign in`() = runTest {
        scenario.keyRejected.value = true
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TODAY) { } }
        runCurrent()
        advanceTimeBy(120_000)
        assertEquals(0, scenario.today.refreshCount)
        scenario.keyRejected.value = false
        runCurrent()
        assertEquals(1, scenario.today.refreshCount)
    }

    @Test
    fun `tells the screen why nothing was refreshed while offline`() = runTest {
        scenario.connectivity.state.value = ConnectionState.OFFLINE
        val results = mutableListOf<AppResult<Unit>>()
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TASKS) { results += it } }
        runCurrent()
        assertEquals(listOf<AppResult<Unit>>(AppResult.Failure(AppError.Offline)), results)
        assertEquals(0, scenario.tasks.refreshCount)
    }

    @Test
    fun `tells the screen the key was rejected instead of refreshing`() = runTest {
        scenario.keyRejected.value = true
        val results = mutableListOf<AppResult<Unit>>()
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TASKS) { results += it } }
        runCurrent()
        assertEquals(listOf<AppResult<Unit>>(AppResult.Failure(AppError.Unauthorized)), results)
    }

    @Test
    fun `an item changed elsewhere refreshes the visible list soon, and a burst of changes reads once`() = runTest {
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TASKS) { } }
        runCurrent()
        assertEquals(1, scenario.tasks.refreshCount)
        repeat(5) {
            scenario.itemChanges.emit(Unit)
            advanceTimeBy(200)
        }
        advanceTimeBy(2_000)
        assertEquals(2, scenario.tasks.refreshCount)
        // The timer starts over after that read (at 1.5 s), so the next one is a full interval later.
        advanceTimeBy(298_000)
        assertEquals(2, scenario.tasks.refreshCount)
        advanceTimeBy(1_000)
        assertEquals(3, scenario.tasks.refreshCount)
    }

    @Test
    fun `while the live stream is up the timer is a fifteen minute safety net`() = runTest {
        keepTasksFresh()
        runCurrent()
        scenario.liveConnected.value = true
        runCurrent()
        // Connecting just after a read does not read again; the events start the next one.
        assertEquals(1, scenario.tasks.refreshCount)
        advanceTimeBy(600_000)
        assertEquals(1, scenario.tasks.refreshCount)
        scenario.itemChanges.emit(Unit)
        advanceTimeBy(2_000)
        assertEquals(2, scenario.tasks.refreshCount)
        advanceTimeBy(900_000)
        assertEquals(3, scenario.tasks.refreshCount)
    }

    @Test
    fun `a dropped live stream brings the screens own cadence back`() = runTest {
        scenario.liveConnected.value = true
        keepTasksFresh()
        runCurrent()
        advanceTimeBy(400_000)
        assertEquals(1, scenario.tasks.refreshCount)
        scenario.liveConnected.value = false
        runCurrent()
        // The read is older than the fresh window, so the drop reads at once and the five-minute timer resumes.
        assertEquals(2, scenario.tasks.refreshCount)
        advanceTimeBy(300_001)
        assertEquals(3, scenario.tasks.refreshCount)
    }

    @Test
    fun `a write reads what is on screen before it returns, and nothing that left the screen`() = runTest {
        val shown = backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TASKS) { } }
        runCurrent()
        assertEquals(1, scenario.tasks.refreshCount)
        scenario.scheduler.afterLocalWrite()
        assertEquals(2, scenario.tasks.refreshCount)
        shown.cancel()
        runCurrent()
        scenario.scheduler.afterLocalWrite()
        assertEquals(2, scenario.tasks.refreshCount)
    }

    @Test
    fun `a list shown after a write reads at once even when its saved answer is recent`() = runTest {
        scenario.clock = { testScheduler.currentTime }
        advanceTimeBy(100_000)
        scenario.scheduler.afterLocalWrite()
        advanceTimeBy(5_000)
        // Saved 10 s ago, before the write five seconds ago: read again.
        backgroundScope.launch { scenario.scheduler.keepFresh(300_000L, { scenario.tasks.refresh() }, { 10_000L }) { } }
        runCurrent()
        assertEquals(1, scenario.tasks.refreshCount)
    }

    @Test
    fun `a recent answer saved after the last write is not read again at once`() = runTest {
        scenario.clock = { testScheduler.currentTime }
        advanceTimeBy(100_000)
        scenario.scheduler.afterLocalWrite()
        advanceTimeBy(20_000)
        backgroundScope.launch { scenario.scheduler.keepFresh(300_000L, { scenario.tasks.refresh() }, { 10_000L }) { } }
        runCurrent()
        assertEquals(0, scenario.tasks.refreshCount)
    }

    @Test
    fun `a write leaves the counts to the caller, so they are read once`() = runTest {
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TASKS) { } }
        runCurrent()
        scenario.scheduler.afterLocalWrite()
        assertEquals(2, scenario.tasks.refreshCount)
        assertEquals(1, scenario.counts.refreshCount)
    }

    @Test
    fun `the echo of this phones own write is not read again`() = runTest {
        scenario.clock = { testScheduler.currentTime }
        scenario.liveConnected.value = true
        keepTasksFresh()
        runCurrent()
        advanceTimeBy(60_000)
        // The server announces the write before its answer reaches the phone.
        scenario.itemChanges.emit(Unit)
        advanceTimeBy(100)
        scenario.scheduler.afterLocalWrite()
        advanceTimeBy(5_000)
        assertEquals(2, scenario.tasks.refreshCount)
    }

    @Test
    fun `a change heard after the writes read is still read`() = runTest {
        scenario.clock = { testScheduler.currentTime }
        scenario.liveConnected.value = true
        keepTasksFresh()
        runCurrent()
        advanceTimeBy(60_000)
        scenario.scheduler.afterLocalWrite()
        advanceTimeBy(100)
        scenario.itemChanges.emit(Unit)
        advanceTimeBy(5_000)
        assertEquals(3, scenario.tasks.refreshCount)
    }

    @Test
    fun `data that does not follow items is not read after a write or an item change`() = runTest {
        var calls = 0
        backgroundScope.launch {
            scenario.scheduler.keepFresh(300_000L, {
                calls++
                AppResult.Success(Unit)
            }, followsItems = false) { }
        }
        runCurrent()
        scenario.scheduler.afterLocalWrite()
        scenario.itemChanges.emit(Unit)
        advanceTimeBy(5_000)
        assertEquals(1, calls)
    }

    /** Tasks kept fresh as a screen does: the loop knows how old the last read is. */
    private fun TestScope.keepTasksFresh() {
        var readAt: Long? = null
        backgroundScope.launch {
            scenario.scheduler.keepFresh(
                300_000L,
                {
                    readAt = testScheduler.currentTime
                    scenario.tasks.refresh()
                },
                { readAt?.let { testScheduler.currentTime - it } }
            ) { }
        }
    }

    @Test
    fun `reports every result to the screen`() = runTest {
        val results = mutableListOf<AppResult<Unit>>()
        backgroundScope.launch { scenario.scheduler.keepFresh(RefreshTarget.TODAY) { results += it } }
        runCurrent()
        advanceTimeBy(60_001)
        assertEquals(2, results.size)
    }

    @Test
    fun `refresh now works while offline and returns the result`() = runTest {
        scenario.connectivity.state.value = ConnectionState.OFFLINE
        scenario.today.refreshResult = app.notesmcp.android.OFFLINE
        val result = scenario.scheduler.refreshNow(RefreshTarget.TODAY)
        assertEquals(app.notesmcp.android.OFFLINE, result)
        assertEquals(1, scenario.today.refreshCount)
    }

    @Test
    fun `a saved answer younger than the fresh window is not fetched again at once`() = runTest {
        var calls = 0
        backgroundScope.launch {
            scenario.scheduler.keepFresh(300_000L, {
                calls++
                AppResult.Success(Unit)
            }, { 10_000L }) { }
        }
        runCurrent()
        assertEquals(0, calls)
        advanceTimeBy(289_999)
        assertEquals(0, calls)
        advanceTimeBy(2)
        assertEquals(1, calls)
    }

    @Test
    fun `an older or missing answer is fetched at once`() = runTest {
        var calls = 0
        backgroundScope.launch {
            scenario.scheduler.keepFresh(300_000L, {
                calls++
                AppResult.Success(Unit)
            }, { FRESH_ENOUGH_MS }) { }
        }
        backgroundScope.launch {
            scenario.scheduler.keepFresh(300_000L, {
                calls++
                AppResult.Success(Unit)
            }) { }
        }
        runCurrent()
        assertEquals(2, calls)
    }
}
