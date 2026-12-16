package app.notesmcp.android.domain.edit

import app.notesmcp.android.domain.task.TaskQuery
import app.notesmcp.android.domain.task.TaskTab
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CatalogUndoTest {
    @Test
    fun `undoing a removed view saves it again under its name with its settings`() {
        val query = TaskQuery(TaskTab.OVERDUE)
        val back = CatalogAction.DeleteView("v1", "Late work", query).undo() as CatalogAction.SaveView
        assertEquals("Late work", back.name)
        assertEquals(query, back.query)
    }

    @Test
    fun `undoing a restore archives the project again`() {
        assertEquals(CatalogAction.ArchiveProject("p1", "Ops"), CatalogAction.UnarchiveProject("p1", "Ops").undo())
    }

    @Test
    fun `undoing an archived chat restores it`() {
        assertEquals(CatalogAction.RestoreChat("c1", "Planner"), CatalogAction.ArchiveChat("c1", "Planner").undo())
    }

    @Test
    fun `a removed view without its settings and other actions offer no undo`() {
        assertNull(CatalogAction.DeleteView("v1").undo())
        assertNull(CatalogAction.DeleteTag("old").undo())
    }
}
