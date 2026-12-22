package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.model.Priority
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
    fun `on an item's page undo puts the previous priority and plan back`() {
        val priority = ItemAction.SetPriority(null, undo = ItemAction.SetPriority(Priority.HIGH))
        assertEquals(ItemAction.SetPriority(Priority.HIGH), priority.inverseOnItem())
        val plan = ItemAction.SetPlan("today", undo = ItemAction.SetPlan("2026-12-24", true))
        assertEquals(ItemAction.SetPlan("2026-12-24", true), plan.inverseOnItem())
        // A batch does not know each item's previous value.
        assertNull(ItemAction.SetPriority(Priority.LOW).inverse())
    }

    @Test
    fun `an added tag has no undo, since the item may already have had it`() {
        assertNull(ItemAction.AddTag("urgent").inverseOnItem())
        assertNull(ItemAction.RemoveTag("urgent").inverse())
    }

    @Test
    fun `renaming a tag onto another tag's name merges it into that tag`() {
        val existing = listOf("bug", "defect")
        assertEquals(CatalogAction.MergeTag("bug", "defect"), renameOrMerge("bug", "#Defect", existing))
        assertEquals(CatalogAction.RenameTag("bug", "issue"), renameOrMerge("bug", "issue", existing))
        // Its own name in another case is a rename the server keeps as it is, not a merge.
        assertEquals(CatalogAction.RenameTag("bug", "BUG"), renameOrMerge("bug", "BUG", existing))
    }
}
