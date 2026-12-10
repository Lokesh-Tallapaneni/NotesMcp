package app.notesmcp.android.domain.edit

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CommentActionsTest {
    @Test
    fun `undo puts an edited comment's text back and brings a deleted one back`() {
        assertEquals(ItemAction.EditComment("c1", "old", "new"), ItemAction.EditComment("c1", "new", "old").inverse())
        assertEquals(ItemAction.RestoreComment("c1"), ItemAction.DeleteComment("c1").inverse())
        assertEquals(ItemAction.DeleteComment("c1"), ItemAction.RestoreComment("c1").inverse())
        assertNull(ItemAction.Comment("hi").inverse())
    }

    @Test
    fun `every comment change reads the thread again and none waits in the outbox`() {
        val changes = listOf(
            ItemAction.Comment("hi"),
            ItemAction.EditComment("c1", "a", "b"),
            ItemAction.DeleteComment("c1"),
            ItemAction.RestoreComment("c1")
        )
        assertTrue(changes.all { it.touchesComments() && !it.queueable() && !it.needsLocalItem() })
    }
}
