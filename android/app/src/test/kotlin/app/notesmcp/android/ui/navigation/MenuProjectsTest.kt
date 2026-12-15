package app.notesmcp.android.ui.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The Menu lists the sidebar's projects (the starred ones, else the busiest) under Projects, as the web does. */
class MenuProjectsTest {
    @Test
    fun `a project entry opens that project and never a screen`() {
        val key = MenuProjects.key("p2")
        assertEquals("p2", MenuProjects.projectIdOf(key))
        assertNull(MenuProjects.projectIdOf(Destination.PROJECTS.name))
    }

    @Test
    fun `the projects follow the Projects entry`() {
        val workspace = listOf("PROJECTS", "RECORDS", "TREE")
        assertEquals(
            listOf("PROJECTS", "p:a", "p:b", "RECORDS", "TREE"),
            MenuProjects.under(workspace, listOf("p:a", "p:b")) { it == "PROJECTS" }
        )
    }

    @Test
    fun `with Projects on the bar they lead the group, and a group without it is left alone`() {
        val leading = MenuProjects.under(listOf("RECORDS"), listOf("p:a"), first = true) { false }
        assertEquals(listOf("p:a", "RECORDS"), leading)
        assertEquals(listOf("ACTIVITY"), MenuProjects.under(listOf("ACTIVITY"), listOf("p:a")) { false })
    }
}
