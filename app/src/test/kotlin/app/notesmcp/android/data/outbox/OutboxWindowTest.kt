package app.notesmcp.android.data.outbox

import java.time.Duration
import org.junit.Assert.assertEquals
import org.junit.Test

class OutboxWindowTest {
    @Test
    fun `a server that does not say keeps the short window`() {
        assertEquals(Duration.ofHours(20), OutboxWindow.staleAfter(null))
    }

    @Test
    fun `a server that remembers keys for thirty days allows a resend for twenty nine`() {
        assertEquals(Duration.ofDays(29), OutboxWindow.staleAfter(30))
    }

    @Test
    fun `a very short memory is not trusted past the short window`() {
        assertEquals(Duration.ofHours(20), OutboxWindow.staleAfter(1))
        assertEquals(Duration.ofHours(20), OutboxWindow.staleAfter(0))
    }

    @Test
    fun `a longer memory gives a longer window`() {
        assertEquals(Duration.ofDays(364), OutboxWindow.staleAfter(365))
        assertEquals(Duration.ofDays(1), OutboxWindow.staleAfter(2))
    }
}
