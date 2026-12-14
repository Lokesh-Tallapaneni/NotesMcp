package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PagesInUseTest {
    private fun menu(inUse: Set<String>?, open: Destination = Destination.TODAY) =
        Destination.menuGroups(canAdmin = true, pagesInUse = inUse, open = open).flatMap { it.destinations }

    @Test
    fun `a new workspace leaves Review, Agents and Records out of the menu`() {
        val shown = menu(emptySet())
        assertFalse(Destination.REVIEW in shown || Destination.AGENTS in shown || Destination.RECORDS in shown)
        assertTrue(Destination.PROJECTS in shown && Destination.SOURCES in shown)
    }

    @Test
    fun `a page in use joins the menu in its place`() {
        val workspace = Destination.menuGroups(true, setOf("records"), Destination.TODAY)
            .first { Destination.PROJECTS in it.destinations }.destinations
        assertEquals(Destination.PROJECTS, workspace[0])
        assertEquals(Destination.RECORDS, workspace[1])
    }

    @Test
    fun `before the server answers every page shows`() {
        val shown = menu(null)
        assertTrue(Destination.REVIEW in shown && Destination.AGENTS in shown && Destination.RECORDS in shown)
    }

    @Test
    fun `the open screen stays listed even when it holds nothing`() {
        assertTrue(Destination.AGENTS in menu(emptySet(), open = Destination.AGENTS))
        assertTrue(Destination.AGENTS in Destination.reachable(true, emptySet(), Destination.AGENTS))
        assertFalse(Destination.AGENTS in Destination.reachable(true, emptySet(), Destination.TODAY))
    }
}
