package app.notesmcp.android.data.outbox

import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

/** A discarded change waits out its Undo before it is dropped, and Undo keeps it. */
@OptIn(ExperimentalCoroutinesApi::class)
class DiscardHoldTest {
    private val holdMs = 8_000L

    @Test
    fun aDiscardIsHiddenAtOnceButDroppedOnlyAfterTheUndoWindow() = runTest {
        val outbox = NoOutbox()
        val hold = DiscardHold(outbox, backgroundScope, holdMs)
        hold.hold(7)
        runCurrent()
        assertEquals(setOf(7L), hold.held.value)
        assertEquals(emptyList<Long>(), outbox.discarded)
        advanceTimeBy(holdMs + 1)
        assertEquals(listOf(7L), outbox.discarded)
        assertEquals(emptySet<Long>(), hold.held.value)
    }

    @Test
    fun undoKeepsTheChange() = runTest {
        val outbox = NoOutbox()
        val hold = DiscardHold(outbox, backgroundScope, holdMs)
        hold.hold(7)
        advanceTimeBy(holdMs / 2)
        hold.undo(7)
        advanceTimeBy(holdMs * 2)
        assertEquals(emptyList<Long>(), outbox.discarded)
        assertEquals(emptySet<Long>(), hold.held.value)
    }

    @Test
    fun discardingTwiceDropsOnce() = runTest {
        val outbox = NoOutbox()
        val hold = DiscardHold(outbox, backgroundScope, holdMs)
        hold.hold(7)
        hold.hold(7)
        advanceTimeBy(holdMs * 2)
        assertEquals(listOf(7L), outbox.discarded)
    }
}
