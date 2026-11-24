package app.notesmcp.android.domain.edit

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ItemActionTouchTest {
    @Test
    fun `posting a comment changes the comment thread`() {
        assertTrue(ItemAction.Comment("hello").touchesComments())
    }

    @Test
    fun `other edits leave the comment thread alone`() {
        val others = listOf(
            ItemAction.Complete(),
            ItemAction.Archive,
            ItemAction.Pin,
            ItemAction.Rename("x", null),
            ItemAction.AddTag("t"),
            ItemAction.SetDue("2026-11-20")
        )
        others.forEach { assertFalse("$it", it.touchesComments()) }
    }
}
