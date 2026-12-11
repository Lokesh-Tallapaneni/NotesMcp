package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordsNavigationTest {
    @Test
    fun `records sit in the workspace group of the menu, not on the phone bar`() {
        val workspace = Destination.menuGroups().first { it.destinations.contains(Destination.PROJECTS) }
        assertTrue(Destination.RECORDS in workspace.destinations)
        assertFalse(Destination.RECORDS in Destination.phoneBar())
    }

    @Test
    fun `records do not offer the add button`() {
        assertFalse(Destination.showsAddButton(Destination.RECORDS, null))
    }

    @Test
    fun `a record and a record type page survive being written as text`() {
        val record = DetailRoute.Record("r1")
        val type = DetailRoute.RecordType("p1", "Job | board")
        assertEquals(record, DetailRoute.decode(record.encode()))
        assertEquals(type, DetailRoute.decode(type.encode()))
    }

    @Test
    fun `a record page hides the add button, a type page too`() {
        assertFalse(Destination.showsAddButton(Destination.TODAY, DetailRoute.Record("r1")))
        assertFalse(Destination.showsAddButton(Destination.TODAY, DetailRoute.RecordType("p", "Job")))
    }

    @Test
    fun `a record form for a new or an existing record survives being written as text`() {
        val fresh = DetailRoute.RecordForm("p1", "Job | board", recordId = null)
        val edit = DetailRoute.RecordForm("p1", "Job | board", recordId = "r1")
        assertEquals(fresh, DetailRoute.decode(fresh.encode()))
        assertEquals(edit, DetailRoute.decode(edit.encode()))
    }

    @Test
    fun `a record form hides the add button`() {
        assertFalse(Destination.showsAddButton(Destination.TODAY, DetailRoute.RecordForm("p", "Job", null)))
    }

    @Test
    fun `an agent's turns page survives being written as text, name included`() {
        val turns = DetailRoute.AgentTurns("01JF0AGENT", "Planner | two")
        assertEquals(turns, DetailRoute.decode(turns.encode()))
    }
}
