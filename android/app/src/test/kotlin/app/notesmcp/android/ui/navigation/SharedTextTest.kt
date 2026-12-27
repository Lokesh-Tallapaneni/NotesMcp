package app.notesmcp.android.ui.navigation

import app.notesmcp.android.di.SharedDraft
import app.notesmcp.android.domain.model.NavCounts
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
    fun `a draft moved to another account is not taken by the one it left`() {
        val moved = SharedDraft("Buy milk", account = "work")
        assertFalse(moved.isFor("home"))
        assertTrue(moved.isFor("work"))
        assertTrue(SharedDraft("shared from another app").isFor("home"))
    }

    @Test
    fun `an account needs you for agents' work, not for a full inbox`() {
        val none = NavCounts(inbox = 4, tasks = 9, notes = 9, today = 3, sourcesAttention = 1)
        assertFalse(needsYou(null))
        assertFalse(needsYou(none))
        assertTrue(needsYou(none.copy(review = 1)))
        assertTrue(needsYou(none.copy(agents = 1)))
    }

    @Test
    fun `nothing shared opens nothing`() {
        assertFalse(opensQuickAdd(null, canWrite = true))
        assertFalse(opensQuickAdd(null, canWrite = false))
    }
}
