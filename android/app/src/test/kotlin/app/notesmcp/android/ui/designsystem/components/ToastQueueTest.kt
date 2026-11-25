package app.notesmcp.android.ui.designsystem.components

import org.junit.Assert.assertEquals
import org.junit.Test

class ToastQueueTest {
    private fun toast(id: Long, undo: Boolean = false) = ToastMessage(id, "t$id", if (undo) ({}) else null)

    @Test
    fun `a second toast replaces the first instead of stacking`() {
        val queue = ToastQueue()
        queue.add(toast(1, undo = true))
        queue.add(toast(2))
        assertEquals(listOf(2L), queue.items.map { it.id })
    }

    @Test
    fun `a queue built for more keeps that many and drops the oldest first`() {
        val queue = ToastQueue(max = 3)
        (1L..5L).forEach { queue.add(toast(it)) }
        assertEquals(listOf(3L, 4L, 5L), queue.items.map { it.id })
    }

    @Test
    fun `the same id is not shown twice`() {
        val queue = ToastQueue()
        queue.add(toast(1))
        queue.add(toast(1))
        assertEquals(1, queue.items.size)
    }

    @Test
    fun `removing one leaves the others in order`() {
        val queue = ToastQueue(max = 3)
        (1L..3L).forEach { queue.add(toast(it)) }
        queue.remove(2)
        assertEquals(listOf(1L, 3L), queue.items.map { it.id })
    }

    @Test
    fun `the timing matches the web spec and gives an action more time`() {
        assertEquals(4000L, ToastTiming.lifetimeMs(toast(1)))
        assertEquals(8000L, ToastTiming.lifetimeMs(toast(1, undo = true)))
        assertEquals(1, ToastTiming.MAX_SHOWN)
    }
}
