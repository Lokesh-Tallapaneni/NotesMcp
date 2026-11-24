package app.notesmcp.android.data.outbox

import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

class KickWhenKeyAcceptedTest {
    private var kicks = 0
    private val kick = OutboxKick { kicks++ }

    @Test
    fun `the queue is sent again when a rejected key is replaced by an accepted one`() = runTest {
        kickWhenKeyAccepted(flowOf(false, true, false), kick)
        assertEquals(1, kicks)
    }

    @Test
    fun `nothing is kicked while the key stays rejected`() = runTest {
        kickWhenKeyAccepted(flowOf(false, true, true), kick)
        assertEquals(0, kicks)
    }

    @Test
    fun `a key that was never rejected causes no extra kick`() = runTest {
        kickWhenKeyAccepted(flowOf(false, false, false), kick)
        assertEquals(0, kicks)
    }

    @Test
    fun `each recovery kicks once`() = runTest {
        kickWhenKeyAccepted(flowOf(true, false, true, false), kick)
        assertEquals(2, kicks)
    }
}
