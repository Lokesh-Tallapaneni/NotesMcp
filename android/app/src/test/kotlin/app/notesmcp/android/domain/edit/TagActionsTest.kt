package app.notesmcp.android.domain.edit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TagActionsTest {
    @Test
    fun `on an item's page undo puts a removed tag back`() {
        assertEquals(ItemAction.AddTag("urgent"), ItemAction.RemoveTag("urgent").inverseOnItem())
        assertEquals(ItemAction.Reopen, ItemAction.Complete().inverseOnItem())
    }

    @Test
    fun `an added tag has no undo, since the item may already have had it`() {
        assertNull(ItemAction.AddTag("urgent").inverseOnItem())
        assertNull(ItemAction.RemoveTag("urgent").inverse())
    }
}
