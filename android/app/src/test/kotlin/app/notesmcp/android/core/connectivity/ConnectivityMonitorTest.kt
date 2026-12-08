package app.notesmcp.android.core.connectivity

import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ConnectivityMonitorTest {
    private class FakeWatcher : NetworkWatcher {
        val flow = MutableSharedFlow<Boolean>(extraBufferCapacity = 8)
        override val hasNetwork: Flow<Boolean> = flow
    }

    private class Harness(scope: TestScope) {
        val watcher = FakeWatcher()
        var probes = 0
        lateinit var monitor: DefaultConnectivityMonitor

        init {
            monitor = DefaultConnectivityMonitor(
                scope = scope.backgroundScope,
                watcher = watcher,
                probe = { probes++ }
            )
        }
    }

    @Test
    fun `starts online`() = runTest {
        assertEquals(ConnectionState.ONLINE, Harness(this).monitor.state.value)
    }

    @Test
    fun `losing the network goes offline`() = runTest {
        val h = Harness(this)
        runCurrent()
        h.watcher.flow.emit(false)
        runCurrent()
        assertEquals(ConnectionState.OFFLINE, h.monitor.state.value)
    }

    @Test
    fun `an unreachable server goes offline and is probed with backoff`() = runTest {
        val h = Harness(this)
        h.monitor.onUnreachable()
        assertEquals(ConnectionState.OFFLINE, h.monitor.state.value)
        advanceTimeBy(4_999)
        assertEquals(0, h.probes)
        advanceTimeBy(2)
        assertEquals(1, h.probes)
        advanceTimeBy(15_000)
        assertEquals(2, h.probes)
        advanceTimeBy(60_000)
        assertEquals(3, h.probes)
        advanceTimeBy(300_000)
        assertEquals(4, h.probes)
        advanceTimeBy(300_000)
        assertEquals(5, h.probes)
    }

    @Test
    fun `any answer brings it back online and stops probing`() = runTest {
        val h = Harness(this)
        h.monitor.onUnreachable()
        advanceTimeBy(5_001)
        h.monitor.onAnswered()
        assertEquals(ConnectionState.ONLINE, h.monitor.state.value)
        val before = h.probes
        advanceTimeBy(600_000)
        assertEquals(before, h.probes)
    }

    @Test
    fun `one server error is tolerated and two show the banner`() = runTest {
        val h = Harness(this)
        h.monitor.onServerTrouble()
        assertEquals(ConnectionState.ONLINE, h.monitor.state.value)
        h.monitor.onServerTrouble()
        assertEquals(ConnectionState.SERVER_ERROR, h.monitor.state.value)
    }

    @Test
    fun `a server that does not answer in time shows the banner at once and is probed`() = runTest {
        val h = Harness(this)
        h.monitor.onNoAnswer()
        assertEquals(ConnectionState.SERVER_ERROR, h.monitor.state.value)
        advanceTimeBy(5_001)
        assertEquals(1, h.probes)
    }

    @Test
    fun `an unreachable server while the phone has a network is the server, not offline`() = runTest {
        val h = Harness(this)
        runCurrent()
        h.watcher.flow.emit(true)
        runCurrent()
        h.monitor.onUnreachable()
        assertEquals(ConnectionState.SERVER_ERROR, h.monitor.state.value)
        advanceTimeBy(5_001)
        h.monitor.onAnswered()
        assertEquals(ConnectionState.ONLINE, h.monitor.state.value)
    }

    @Test
    fun `no answer while the network is gone stays offline`() = runTest {
        val h = Harness(this)
        runCurrent()
        h.watcher.flow.emit(false)
        runCurrent()
        h.monitor.onNoAnswer()
        assertEquals(ConnectionState.OFFLINE, h.monitor.state.value)
    }

    @Test
    fun `an answer between server errors resets the count`() = runTest {
        val h = Harness(this)
        h.monitor.onServerTrouble()
        h.monitor.onAnswered()
        h.monitor.onServerTrouble()
        assertEquals(ConnectionState.ONLINE, h.monitor.state.value)
    }

    @Test
    fun `regaining the network probes at once instead of waiting`() = runTest {
        val h = Harness(this)
        runCurrent()
        h.watcher.flow.emit(false)
        runCurrent()
        h.watcher.flow.emit(true)
        runCurrent()
        assertEquals(1, h.probes)
    }
}
