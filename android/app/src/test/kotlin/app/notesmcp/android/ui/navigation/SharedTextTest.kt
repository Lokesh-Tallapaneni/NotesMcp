package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SharedTextTest {
    @Test
    fun `shared text opens quick add for a key that can write`() {
        assertTrue(opensQuickAdd("buy milk", canWrite = true))
        assertTrue(opensQuickAdd("", canWrite = true))
    }

    @Test
    fun `a view only key never gets quick add from a share`() {
        assertFalse(opensQuickAdd("buy milk", canWrite = false))
    }

    @Test
    fun `nothing shared opens nothing`() {
        assertFalse(opensQuickAdd(null, canWrite = true))
        assertFalse(opensQuickAdd(null, canWrite = false))
    }
}
